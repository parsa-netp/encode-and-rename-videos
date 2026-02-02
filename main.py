import subprocess
import os
import json
import re
from tqdm import tqdm

VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v")
MIN_FOLDER_SIZE_MB = 5000  

# ---------- helpers ----------
def run_check_output(cmd):
    return subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode().strip()

def get_total_frames(path):
    try:
        s = run_check_output([
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=nb_frames",
            "-of", "default=noprint_wrappers=1:nokey=1",
            path
        ])
        return int(s)
    except Exception:
        return None

def get_file_size_mb(path):
    return os.path.getsize(path) / (1024*1024)


def get_folder_size_mb(folder):
    total = 0
    for root, _, files in os.walk(folder):
        for f in files:
            if f.lower().endswith(VIDEO_EXTS):
                total += os.path.getsize(os.path.join(root, f))
    return total / (1024 * 1024)




# ---------- encode with progress ----------
def encode_hevc_nvenc(input_video, output_video, cq=22, preset="slow"):
    """
    Encode video using HEVC NVENC (GPU) with progress bar.
    Lower cq = higher quality.
    """
    total_frames = get_total_frames(input_video) or 100000
    cmd = [
        "ffmpeg", "-y",
        "-i", input_video,
        "-c:v", "hevc_nvenc",  # changed to HEVC NVENC
        "-preset", preset,      # e.g., slow, medium, fast
        "-cq", str(cq),         # lower = better quality
        "-c:a", "copy",
        "-progress", "pipe:1",  # <--- this prints progress info
        output_video
    ]
    
    print(f"\nEncoding: {input_video} → {output_video}\n")
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)
    pbar = tqdm(total=total_frames, unit="frame", dynamic_ncols=True)
    frame_re = re.compile(r"frame=\s*(\d+)")
    
    while True:
        line = proc.stderr.readline()
        if not line:
            break
        m = frame_re.search(line)
        if m:
            pbar.n = min(int(m.group(1)), total_frames)
            pbar.refresh()
    
    proc.wait()
    pbar.close()
    
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd)
    
    print("HEVC NVENC Encoding finished.\n")


# ---------- GPU VMAF ----------
def calculate_vmaf_gpu(input_video, output_video, fragment=1000, temp_log="vmaf_gpu.json"):
    if os.path.exists(temp_log):
        os.remove(temp_log)
    total_frames = get_total_frames(input_video) or 150000
    interval = max(1, total_frames // fragment)
    cmd = [
        "ffmpeg",
        "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", output_video,
        "-hwaccel", "cuda", "-hwaccel_output_format", "cuda", "-i", input_video,
        "-filter_complex",
        f"[0:v]hwdownload,format=nv12[dist];"
        f"[1:v]hwdownload,format=nv12[ref];"
        f"[dist][ref]libvmaf=n_threads=8:n_subsample={interval}:log_fmt=json:log_path={temp_log}",
        "-f", "null", "-"
    ]
    print(f"Attempting GPU VMAF (sampling every {interval}th frame) ...")
    subprocess.run(cmd, check=True)
    if not os.path.exists(temp_log):
        raise RuntimeError("vmaf log not found after GPU run")
    with open(temp_log, "r") as f:
        data = json.load(f)
    os.remove(temp_log)
    return data["pooled_metrics"]["vmaf"]["mean"]

# ---------- CPU VMAF fallback ----------
def calculate_vmaf_cpu(input_video, output_video, fragment=500, temp_log="vmaf_cpu.json"):
    if os.path.exists(temp_log):
        os.remove(temp_log)
    total_frames = get_total_frames(input_video) or 150000
    interval = max(1, total_frames // fragment)
    cmd = [
        "ffmpeg",
        "-i", output_video,
        "-i", input_video,
        "-filter_complex",
        f"[0:v][1:v]libvmaf=n_threads=8:n_subsample={interval}:log_fmt=json:log_path={temp_log}",
        "-f", "null", "-"
    ]
    print(f"Running CPU VMAF (sampling every {interval}th frame) ...")
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)
    pbar = tqdm(total=fragment, unit="sample", dynamic_ncols=True)
    for line in proc.stderr:
        if "frame=" in line:
            pbar.update(1)
    proc.wait()
    pbar.close()
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd)
    if not os.path.exists(temp_log):
        raise RuntimeError("vmaf log not found after CPU run")
    with open(temp_log, "r") as f:
        data = json.load(f)
    os.remove(temp_log)
    return data["pooled_metrics"]["vmaf"]["mean"]

# ---------- main workflow ----------
def encode_and_check(input_video, output_video, vmaf_threshold=95.0):
    orig_size = get_file_size_mb(input_video)
    print(f"Original file size: {orig_size:.2f} MB")

    # 1️⃣ Encode
    encode_hevc_nvenc(input_video, output_video, cq=26, preset="p1")
    enc_size = get_file_size_mb(output_video)
    print(f"Encoded file size: {enc_size:.2f} MB")
    print(f"Size difference: {enc_size-orig_size:.2f} MB ({100*(enc_size-orig_size)/orig_size:.1f}%)\n")

    # 2️⃣ If encoded is larger, delete encoded & keep original
    if enc_size >= orig_size:
        print("Encoded file is larger than original. Keeping original and removing encoded.")
        os.remove(output_video)
        return None, "skipped", orig_size, enc_size

    # 3️⃣ VMAF check
    try:
        vmaf_score = calculate_vmaf_gpu(input_video, output_video, fragment=1000)
        print(f"GPU VMAF succeeded: {vmaf_score:.2f}")
        used = "gpu"
    except Exception as e:
        print(f"GPU VMAF failed ({e}). Falling back to CPU VMAF ...")
        vmaf_score = calculate_vmaf_cpu(input_video, output_video, fragment=500)
        print(f"CPU VMAF result: {vmaf_score:.2f}")
        used = "cpu"

    # 4️⃣ Keep or delete original based on VMAF
    if vmaf_score >= vmaf_threshold:
        print(f"VMAF {vmaf_score:.2f} >= {vmaf_threshold}. Deleting original.")
        os.remove(input_video)
    else:
        print(f"VMAF {vmaf_score:.2f} < {vmaf_threshold}. Keeping original.")

    return vmaf_score, used, orig_size, enc_size

# ---------- run ----------


if __name__ == "__main__":
    INPUT_DIR = r"E:\Development\Python\AV1\Input-file"
    OUTPUT_DIR = os.path.join(INPUT_DIR, "Encoded")
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    folder_size = get_folder_size_mb(INPUT_DIR)
    print(f"Total folder size: {folder_size:.2f} MB")

    # 🔹 WHOLE-FOLDER CHECK
    if folder_size < MIN_FOLDER_SIZE_MB:
        print("Folder already small — skipping encoding.")
        exit(0)

    for filename in os.listdir(INPUT_DIR):
        if not filename.lower().endswith(VIDEO_EXTS):
            continue

        input_path = os.path.join(INPUT_DIR, filename)
        name, _ = os.path.splitext(filename)
        output_path = os.path.join(OUTPUT_DIR, f"{name}_encoded.mkv")

        print(f"\nProcessing: {filename}")
        SCORE, PATH_USED, ORIG_MB, ENC_MB = encode_and_check(
            input_path, output_path, vmaf_threshold=95.0
        )
        print(f"Original: {ORIG_MB:.2f} MB → Encoded: {ENC_MB:.2f} MB")