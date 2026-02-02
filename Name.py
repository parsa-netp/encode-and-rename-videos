import os
import re

# ================== SETTINGS ==================
FILE_DIRECTORY = r"D:\MOVIES\Animation"
RECURSIVE = True   # True = scan subfolders, False = current folder only
# ==============================================

video_extensions = {
    '.mp4', '.mkv', '.avi', '.mov', '.wmv',
    '.flv', '.webm', '.m4v', '.mpg', '.mpeg'
}

junk_keywords = [
    r"10bit", r"WEBRip", r"BluRay", r"x265", r"HEVC", r"2CH", r"PSA", r"SoftSub",
    r"DigiMoviez", r"Ganool", r"MkvCage", r"IMAX", r"BrRip", r"HDR", r"EXTENDED",
    r"8CH", r"Dubbed", r"Farsi", r"x264", r"RM", r"afm72", r"ShAaNiG", r"6CH",
    r"YTS", r"YIFY", r"AAC", r"AC3", r"720p", r"1080p", r"2160p", r"DV",
    r"Tigole", r"REMASTERED", r"WEB", r"DL", r"XVID", r"4K", r"HQ", r"ETRG",
    r"H264", r"RARBG", r"www", r"UNRATED", r"30NAMA", r"DDP5", r"anoXmous",
    r"Moviefilm",r"REPACK",r"AvaMovie",r"Joy",r"com",r"P30Day",r"812MB",r"HDTV",
    r"Heteam",r"Downloadha",r"Dd5",r"305Mb",r"Dual",r"Audio",r"Dedesc",r"Amzn"
]

path_list = []
output_names = []
output_file_names = []

# ---------- FILE SCAN ----------
if RECURSIVE:
    walker = os.walk(FILE_DIRECTORY)
else:
    walker = [(FILE_DIRECTORY, [], os.listdir(FILE_DIRECTORY))]

for root, _, files in walker:
    for file in files:
        full_path = os.path.join(root, file)
        if os.path.isfile(full_path):
            name, ext = os.path.splitext(file)
            if ext.lower() in video_extensions:
                path_list.append(full_path)
                output_names.append(name)

# ---------- CLEAN NAME ----------
def extract_title_year(filename):
    # Remove extension
    name = filename.rsplit(".", 1)[0]
    # Remove anything in [brackets]
    name = re.sub(r"\[.*?\]", "", name)
    
    # Split by dots, underscores, hyphens, spaces
    parts = re.split(r"[._\-\s]+", name)

    clean_parts = []
    year = "Unknown"
    for part in parts:
        if re.match(r"(19|20)\d{2}", part):
            year = part  # save year
        elif any(re.search(pat, part, re.IGNORECASE) for pat in junk_keywords):
            continue  # skip junk
        else:
            clean_parts.append(part)

    # Join remaining parts as title and capitalize first letter of each word
    title = " ".join(clean_parts).title()
    return title.strip(), year



for f in output_names:
    title, year = extract_title_year(f)
    if year == "Unknown":
        output_file_names.append(title)
    else:
        output_file_names.append(f"{title} {year}")

# ---------- RENAME FILES ----------
for old_path, new_name in zip(path_list, output_file_names):
    folder = os.path.dirname(old_path)
    _, ext = os.path.splitext(old_path)
    new_path = os.path.join(folder, new_name + ext)

    if old_path != new_path and not os.path.exists(new_path):
        os.rename(old_path, new_path)
        print(f"{os.path.basename(old_path)}  →  {new_name + ext}")

print("\nDone.")
