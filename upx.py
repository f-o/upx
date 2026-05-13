#!/usr/bin/env python3

import json
import os
import subprocess
import sys
from pathlib import Path
import questionary
import shutil
import requests
from termcolor import colored
from tqdm import tqdm
from pymediainfo import MediaInfo

CONFIG_FILE = Path(__file__).parent / "config.json"
TEMP_DIR = Path(__file__).parent / "temp_screenshots"
TRACKER_CONFIG_FILE = Path(__file__).parent / "trackers.json"


def load_config():
    with open(CONFIG_FILE, "r") as f:
        return json.load(f)


def save_config(config):
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)


def get_image_host():
    config = load_config()
    hosts = list(config["image_hosts"].keys())
    host_names = [config["image_hosts"][h]["name"] for h in hosts]
    
    default_host = None
    if config.get("last_image_host") in hosts:
        default_host = config["image_hosts"][config["last_image_host"]]["name"]

    choice = questionary.select(
        "Which image host would you like to use?",
        choices=host_names,
        default=default_host
    ).ask()
    
    selected_host = hosts[host_names.index(choice)]
    config["last_image_host"] = selected_host
    check_host_config(selected_host, config)
    save_config(config)
    
    return selected_host


def check_host_config(host, config):
    if host == "catbox":
        if not config["image_hosts"]["catbox"]["userhash"]:
            userhash = questionary.text(
                "Enter your Catbox userhash:"
            ).ask()
            config["image_hosts"]["catbox"]["userhash"] = userhash
            save_config(config)

    elif host == "imgbb":
        if not config["image_hosts"]["imgbb"]["api_key"]:
            api_key = questionary.text(
                "Enter your ImgBB API key:"
            ).ask()
            config["image_hosts"]["imgbb"]["api_key"] = api_key
            save_config(config)

    elif host == "ptscreens":
        if not config["image_hosts"]["ptscreens"]["api_key"]:
            api_key = questionary.text(
                "Enter your PtScreens API key:"
            ).ask()
            config["image_hosts"]["ptscreens"]["api_key"] = api_key
            save_config(config)


def ask_contact_sheet():
    return questionary.select(
        "Do you want to create a contact sheet as well?",
        choices=["Yes", "No"]
    ).ask() == "Yes"


def vcsi_available():
    return shutil.which("vcsi") is not None


def mkbrr_available():
    return shutil.which("mkbrr") is not None


def load_tracker_config():
    if TRACKER_CONFIG_FILE.exists():
        try:
            with open(TRACKER_CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            return {"trackers": {}}
    return {"trackers": {}}


def save_tracker_config(data):
    with open(TRACKER_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def select_tracker():
    config = load_config()
    tracker_data = load_tracker_config()
    trackers = tracker_data.get("trackers", {}).copy()

    default_tracker_name = config.get("last_tracker_name")
    default_tracker_announce = config.get("last_tracker_announce_url")
    if default_tracker_name and default_tracker_name not in trackers and default_tracker_announce:
        trackers[default_tracker_name] = default_tracker_announce

    choices = []
    default_choice = None

    for name, announce_url in trackers.items():
        choice_value = (name, announce_url)
        choices.append(questionary.Choice(
            title=f"{name} ({announce_url})",
            value=choice_value
        ))
        if name == default_tracker_name and announce_url == default_tracker_announce:
            default_choice = choice_value

    choices.append(questionary.Choice(title="Add a new tracker", value=("new", None)))

    selection = questionary.select(
        "Select a tracker to use for torrent creation:",
        choices=choices,
        default=default_choice
    ).ask()

    if not selection:
        print("No tracker selected. Exiting.")
        sys.exit(1)

    tracker_name, announce_url = selection

    if tracker_name == "new":
        tracker_name = questionary.text("Enter a name for this tracker:").ask()
        announce_url = questionary.text("Enter the tracker's announce URL:").ask()
        if tracker_name and announce_url:
            trackers[tracker_name] = announce_url
            tracker_data["trackers"] = trackers
            save_tracker_config(tracker_data)
        else:
            print("Invalid tracker name or announce URL")
            sys.exit(1)

    if tracker_name not in trackers or trackers[tracker_name] != announce_url:
        trackers[tracker_name] = announce_url
        tracker_data["trackers"] = trackers
        save_tracker_config(tracker_data)

    config["last_tracker_name"] = tracker_name
    config["last_tracker_announce_url"] = announce_url
    save_config(config)

    return tracker_name, announce_url


def get_config_path(config, key, default):
    return Path(config.get(key, default)).expanduser()


def get_user_input():
    path_input = questionary.text(
        "Enter file or folder path:"
    ).ask()

    if not path_input:
        print("No path entered. Exiting.")
        sys.exit(1)

    path_input = path_input.strip()
    if (path_input.startswith('"') and path_input.endswith('"')) or (
        path_input.startswith("'") and path_input.endswith("'")
    ):
        path_input = path_input[1:-1]

    return Path(path_input).expanduser()


def get_video_files(folder):
    video_extensions = {'.mp4', '.mkv', '.avi', '.flv', '.mov', '.wmv', '.webm'}
    videos = []
    
    for file in Path(folder).rglob('*'):
        if file.suffix.lower() in video_extensions:
            videos.append(file)
    
    return sorted(videos)


def select_video(videos):
    video_names = [v.name for v in videos]
    
    choice = questionary.select(
        "Select which video file to use for screenshots:",
        choices=video_names
    ).ask()
    
    return videos[video_names.index(choice)]


def get_video_duration(video_path):
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
            capture_output=True, text=True, check=True
        )
        return float(result.stdout.strip())
    except Exception as e:
        print(f"{colored('Error getting video duration:', 'red')} {e}")
        return None


def generate_timestamps(duration, num_screenshots, start_time):
    if duration <= start_time:
        return [start_time]
    
    safe_duration = duration * 0.95
    interval = (safe_duration - start_time) / (num_screenshots - 1) if num_screenshots > 1 else 0
    timestamps = [start_time + (i * interval) for i in range(num_screenshots)]
    return timestamps


def take_screenshots(video_path, num_screenshots, start_time):
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    
    duration = get_video_duration(video_path)
    if duration is None:
        print("Failed to get video duration")
        return []
    
    timestamps = generate_timestamps(duration, num_screenshots, start_time)
    
    screenshots = []
    video_name = video_path.stem
    
    for idx, timestamp in enumerate(tqdm(timestamps, desc="Screenshots  ", unit="shot", colour='BLUE'), 1):
        output_filename = TEMP_DIR / f"screenshot_{video_name}_screen_{idx:02}.png"
        
        try:
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "panic",
                "-ss", str(timestamp), "-i", str(video_path),
                "-frames:v", "1", str(output_filename)
            ]
            subprocess.run(cmd, check=True)
            screenshots.append(output_filename)
        except subprocess.CalledProcessError as e:
            tqdm.write(f"Error generating screenshot: {e}")
    
    return screenshots


def create_contact_sheet(video_path, output_path):
    try:
        subprocess.run(["vcsi", str(video_path), "-o", str(output_path)], check=True)
        return output_path
    except subprocess.CalledProcessError as e:
        print(f"Error creating contact sheet: {e}")
        return None


def create_torrent(source_path, announce_url, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    torrent_name = f"{source_path.name}.torrent"
    output_path = output_dir / torrent_name
    try:
        mkbrr_command = [
            "mkbrr", "create",
            "--tracker", announce_url,
            "--output", str(output_path),
            "--private", str(source_path),
            "--workers", "4"
        ]
        print(f"{colored('Creating torrent with command:', 'blue')} {' '.join(mkbrr_command)}")
        subprocess.run(mkbrr_command, check=True)
        return output_path
    except subprocess.CalledProcessError as e:
        print(f"{colored('Error creating torrent:', 'red')} {e}")
        if e.stdout:
            print(f"stdout: {e.stdout}")
        if e.stderr:
            print(f"stderr: {e.stderr}")
        return None


def generate_mediainfo(video_path, output_path):
    try:
        media_info = MediaInfo.parse(str(video_path), output="text", full=False)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(media_info)

        return media_info
    except Exception as e:
        print(f"Error generating mediainfo: {e}")
        return None


def write_description(output_path, urls, mediainfo_text, template=""):
    with open(output_path, "w", encoding="utf-8") as f:
        if template:
            f.write(template.format(
                mediainfo=mediainfo_text or "",
                screenshots="\n".join(f"[img]{url}[/img]" for url in urls)
            ))


def upload_to_catbox(image_path, userhash, endpoint):
    try:
        with open(image_path, 'rb') as f:
            files = {'fileToUpload': f}
            data = {'reqtype': 'fileupload', 'userhash': userhash}
            response = requests.post(
                endpoint,
                files=files,
                data=data,
                timeout=30
            )
            response.raise_for_status()
            return response.text.strip()
    except Exception as e:
        print(f"{colored('Error uploading to Catbox:', 'red')} {e}")
        return None


def upload_to_imgbb(image_path, api_key, endpoint):
    try:
        with open(image_path, "rb") as f:
            files = {"image": f}
            params = {"key": api_key}
            result = subprocess.run(
                ["curl", "-s", "-F", "image=@" + str(image_path),
                 f"{endpoint}?key={api_key}"],
                capture_output=True, text=True, check=True
            )
            response_data = json.loads(result.stdout.strip())
            if response_data.get("success"):
                return response_data["data"]["url"]
            else:
                print(f"ImgBB upload failed: {response_data.get('error', 'Unknown error')}")
                return None
    except json.JSONDecodeError as e:
        print(f"Error parsing ImgBB response: {e}")
        return None
    except Exception as e:
        print(f"Error uploading to ImgBB: {e}")
        return None


def upload_to_ptscreens(image_path, api_key, endpoint):
    try:
        result = subprocess.run(
            ["curl", "--fail-with-body", "-X", "POST",
             "-H", f"X-API-Key: {api_key}",
             "-H", "Content-Type: multipart/form-data",
             "-F", f"source=@{image_path}",
             endpoint],
            capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            print(f"PtScreens upload failed (exit code {result.returncode})")
            if result.stdout:
                print(f"Response: {result.stdout}")
            if result.stderr:
                print(f"Error: {result.stderr}")
            return None
        response_data = json.loads(result.stdout.strip())
        if response_data.get("status_code") == 200:
            return response_data["image"]["url"]
        return None
    except Exception as e:
        print(f"Error uploading to PtScreens: {e}")


def upload_screenshots(screenshots, host):
    config = load_config()
    results = []
    
    for screenshot in tqdm(screenshots, desc="Uploading    ", unit="file", colour='BLUE'):
        if host == "catbox":
            userhash = config["image_hosts"]["catbox"]["userhash"]
            endpoint = config["image_hosts"]["catbox"]["endpoint"]
            url = upload_to_catbox(screenshot, userhash, endpoint)
        elif host == "imgbb":
            api_key = config["image_hosts"]["imgbb"]["api_key"]
            endpoint = config["image_hosts"]["imgbb"]["endpoint"]
            url = upload_to_imgbb(screenshot, api_key, endpoint)
        elif host == "ptscreens":
            api_key = config["image_hosts"]["ptscreens"]["api_key"]
            endpoint = config["image_hosts"]["ptscreens"]["endpoint"]
            url = upload_to_ptscreens(screenshot, api_key, endpoint)
        
        if url:
            results.append(url)
        else:
            tqdm.write(f"{colored('Failed to upload:', 'red')} {screenshot.name}")
            exit(1)
            
    
    return results


def cleanup_temp_files():
    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
        print(f"{colored('Temporary files cleaned up', 'blue')}")


def main():
    try:
        if not mkbrr_available():
            print("mkbrr is not installed. Install mkbrr before running this script.")
            sys.exit(1)

        host = get_image_host()
        create_sheet = ask_contact_sheet()
        if create_sheet and not vcsi_available():
            print("vcsi is not installed. Install vcsi to create contact sheets.")
            sys.exit(1)
        
        tracker_name, announce_url = select_tracker()
        
        user_path = get_user_input()
        if user_path.is_file():
            torrent_source = user_path
            video_file = user_path
        elif user_path.is_dir():
            videos = get_video_files(user_path)
            if not videos:
                print("No video files found in the folder")
                return
            video_file = select_video(videos)
            torrent_source = user_path
        else:
            print("Invalid path")
            return
        
        config = load_config()
        num_screenshots = config["num_screenshots"]
        start_time = config["screenshot_start_time"]
        mediainfo_path = get_config_path(config, "mediainfo_file", "~/mediainfo.txt")
        description_path = get_config_path(config, "description_file", "~/description.txt")
        torrent_output_dir = get_config_path(config, "torrent_output_dir", "~/")
        screenshots = take_screenshots(video_file, num_screenshots, start_time)
        description_template = config.get("description_template", "")
        
        contact_sheet = None
        if create_sheet and screenshots:
            contact_path = TEMP_DIR / f"contact_sheet_{video_file.stem}.png"
            contact_sheet = create_contact_sheet(video_file, contact_path)
        
        if screenshots:
            urls = upload_screenshots(screenshots, host)
            print(f"{colored(f'Successfully uploaded {len(urls)} screenshots', 'green')}")
            
            if contact_sheet:
                contact_urls = upload_screenshots([contact_sheet], host)
                if contact_urls:
                    print("\nContact sheet URL:")
                    print(f"  {contact_urls[0]}")
        else:
            print(f"{colored('No screenshots were generated', 'red')}")

        mediainfo_text = generate_mediainfo(video_file, mediainfo_path)
        if mediainfo_text is not None:
            print(f"{colored('Mediainfo written to  :', 'green')} {mediainfo_path}")
            write_description(description_path, urls, mediainfo_text, description_template)
            print(f"{colored('Description written to :', 'green')} {description_path}")

        torrent_file = create_torrent(torrent_source, announce_url, torrent_output_dir)
        if not torrent_file:
            print(f"{colored('Failed to create torrent', 'red')}")
            sys.exit(1)

        cleanup_temp_files()
    
    except KeyboardInterrupt:
        print(f"\n\n{colored(f'Cancelled by user', 'red')}")
        cleanup_temp_files()
        sys.exit(0)
    except Exception as e:
        print(f"{colored('Error:', 'red')} {e}")
        cleanup_temp_files()
        sys.exit(1)


if __name__ == "__main__":
    main()
