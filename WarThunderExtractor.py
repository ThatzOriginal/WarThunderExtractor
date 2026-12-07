"""
War Thunder Forum Extractor - GUI Edition

Features:
- Extracts the original post from a War Thunder forum topic
- Saves title.txt, post.txt, and post_debug.html
- Downloads images into an images folder (optional)
- Keeps the highest-resolution variant of each Discourse image
- Uses perceptual image matching to catch resized/recompressed duplicates
- Converts post formatting and YouTube embeds to Markdown-friendly text
- Tkinter GUI with progress, live log, settings, and Open Folder

py -m PyInstaller --onefile --windowed --name WarThunderExtractor WarThunderExtractor.py  
"""

import hashlib
import json
import mimetypes
import math
import queue
import re
import shutil
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from PIL import Image
from io import BytesIO


APP_NAME = "War Thunder Extractor"
APP_VERSION = "1.0.1"
BASE_FORUM_URL = "https://forum.warthunder.com"
DEFAULT_OUTPUT_FOLDER = Path.cwd() / "WarThunder_Export"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json,image/avif,image/webp,image/*,*/*",
}

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
    ".bmp", ".svg", ".tif", ".tiff",
}


def log_message(message, logger=None):
    """Send a message to the GUI logger, or print it when used standalone."""
    if logger:
        logger(message)
    else:
        print(message)


def is_image_url(url):
    if not url:
        return False
    return Path(urlparse(url).path).suffix.lower() in IMAGE_EXTENSIONS


def clear_images_folder(images_folder, logger=None):
    """Delete and recreate the images folder."""
    if images_folder.exists():
        shutil.rmtree(images_folder)
    images_folder.mkdir(parents=True, exist_ok=True)
    log_message("Cleared images folder.", logger)


def extract_image_urls(post, base_url):
    """Find image URLs in image elements, links, lazy-load attributes, srcsets and CSS."""
    image_urls = set()
    attributes = (
        "src", "href", "data-src", "data-original", "data-image",
        "data-lazy-src", "data-url",
    )

    for element in post.find_all(True):
        for attribute in attributes:
            value = element.get(attribute)
            if not value:
                continue
            values = value if isinstance(value, list) else [value]
            for item in values:
                item = str(item).strip()
                if not item or item.startswith("upload://"):
                    continue
                if item.startswith(("http://", "https://", "//", "/")):
                    image_urls.add(urljoin(base_url, item))

        srcset = element.get("srcset")
        if srcset:
            for item in srcset.split(","):
                image_url = item.strip().split(" ")[0]
                if image_url:
                    image_urls.add(urljoin(base_url, image_url))

        style = element.get("style", "")
        for match in re.findall(
            r"""url\(\s*['"]?(.*?)['"]?\s*\)""",
            style,
            flags=re.IGNORECASE,
        ):
            if match:
                image_urls.add(urljoin(base_url, match.strip()))

    # Keep URLs with known image extensions, and include URLs from <img>
    # elements even when the server uses extensionless image URLs.
    filtered_urls = {url for url in image_urls if is_image_url(url)}

    for image in post.find_all("img"):
        for attribute in attributes:
            value = image.get(attribute)
            if not value:
                continue
            values = value if isinstance(value, list) else [value]
            for item in values:
                item = str(item).strip()
                if item.startswith("upload://"):
                    continue
                if item.startswith(("http://", "https://", "//", "/")):
                    filtered_urls.add(urljoin(base_url, item))

    return sorted(filtered_urls)


def detect_image_extension(content, content_type, url):
    """Determine image extension using file signatures, headers, then URL."""
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if content.startswith(b"BM"):
        return ".bmp"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return ".webp"
    if content.startswith(b"II*\x00") or content.startswith(b"MM\x00*"):
        return ".tif"
    if content.lstrip().startswith(b"<?xml") or b"<svg" in content[:500].lower():
        return ".svg"

    content_type = (content_type or "").split(";")[0].strip().lower()
    extension = mimetypes.guess_extension(content_type)
    if extension:
        if extension == ".jpe":
            extension = ".jpg"
        return extension

    extension = Path(urlparse(url).path).suffix.lower()
    return extension if extension in IMAGE_EXTENSIONS else None


def canonical_image_key(url):
    """
    Normalize common Discourse image variants to a shared identity.

    Discourse may expose the same upload through /original/, /optimized/,
    and /thumbnails/ paths, and may append dimensions to resized filenames.
    """
    parsed = urlparse(url)
    path = unquote(parsed.path)
    path = re.sub(r"/(?:optimized|thumbnails)/", "/original/", path, flags=re.I)

    # Common resized filename suffixes: _640x480 and _2_10.
    path = re.sub(r"_(\d{2,5})x(\d{2,5})(?=\.[^.]+$)", "", path, flags=re.I)
    path = re.sub(r"_\d+_\d+(?=\.[^.]+$)", "", path, flags=re.I)

    return (parsed.netloc.lower(), path.lower())


def image_dimensions(content):
    """Return (width, height), or (0, 0) if Pillow cannot decode the image."""
    try:
        with Image.open(BytesIO(content)) as image:
            return image.size
    except Exception:
        return (0, 0)


def perceptual_image_hash(content):
    """
    Build a 64-bit perceptual hash. Unlike SHA-256, this stays similar when
    the same picture is resized or recompressed.
    """
    try:
        with Image.open(BytesIO(content)) as source:
            pixels = list(
                source.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
                .getdata()
            )

        # Low-frequency 2-D DCT coefficients (8 x 8).
        coefficients = []
        for v in range(8):
            for u in range(8):
                total = 0.0
                for y in range(32):
                    cy = math.cos((2 * y + 1) * v * math.pi / 64)
                    row_offset = y * 32
                    for x in range(32):
                        total += pixels[row_offset + x] * math.cos(
                            (2 * x + 1) * u * math.pi / 64
                        ) * cy
                coefficients.append(total)

        # Ignore the DC coefficient when calculating the median.
        values = coefficients[1:]
        ordered = sorted(values)
        median = ordered[len(ordered) // 2]
        result = 0
        for value in coefficients:
            result = (result << 1) | (1 if value > median else 0)
        return result
    except Exception:
        return None


def perceptual_hash_distance(first, second):
    """Number of differing bits between two 64-bit perceptual hashes."""
    return (first ^ second).bit_count()


def download_images(image_urls, session, images_folder, logger=None, progress=None):
    """
    Download candidate images, then save only the largest variant per image.

    The selection uses actual decoded pixel dimensions rather than URL suffixes.
    Identical byte streams are also deduplicated as a final safeguard.
    """
    total = len(image_urls)
    candidates = []

    for index, url in enumerate(image_urls, start=1):
        try:
            log_message(f"Checking image {index}/{total}: {url}", logger)
            response = session.get(
                url,
                headers={
                    "Referer": BASE_FORUM_URL + "/",
                    "Accept": "image/avif,image/webp,image/*,*/*",
                },
                timeout=30,
            )
            response.raise_for_status()
            content = response.content

            if not content:
                log_message("Skipped: Empty response.", logger)
                continue

            content_type = response.headers.get("Content-Type", "")
            extension = detect_image_extension(content, content_type, url)
            if not extension:
                log_message(
                    f"Skipped: Response does not appear to be an image. "
                    f"Content-Type: {content_type}",
                    logger,
                )
                continue

            width, height = image_dimensions(content)
            candidates.append({
                "url": url,
                "content": content,
                "extension": extension,
                "dimensions": (width, height),
                "area": width * height,
                "aspect": (width / height) if height else 0,
                "perceptual_hash": perceptual_image_hash(content),
                "key": canonical_image_key(url),
                "index": index,
                "content_type": content_type,
                "disposition": response.headers.get("Content-Disposition", ""),
            })

        except requests.RequestException as error:
            log_message(f"Failed to download {url}: {error}", logger)
        except Exception as error:
            log_message(f"Unexpected error downloading {url}: {error}", logger)

        if progress:
            progress(index, total)

    # Keep the largest pixel-area candidate for each normalized upload identity.
    best_by_key = {}
    for candidate in candidates:
        key = candidate["key"]
        current = best_by_key.get(key)
        if current is None or candidate["area"] > current["area"]:
            best_by_key[key] = candidate

    selected = list(best_by_key.values())

    # Sort largest first so that when perceptually identical resized copies
    # are found, the highest-pixel-count copy is the one retained.
    selected.sort(key=lambda item: item["area"], reverse=True)

    # Deduplicate exact files and visually identical resized/recompressed files.
    # The aspect-ratio guard helps avoid merging different images that happen
    # to have similar layouts (for example, separate pages from one document).
    seen_hashes = set()
    final_candidates = []
    for candidate in selected:
        content_hash = hashlib.sha256(candidate["content"]).hexdigest()
        if content_hash in seen_hashes:
            log_message(
                f"Skipped byte-identical duplicate: {candidate['url']}", logger
            )
            continue

        candidate_hash = candidate["perceptual_hash"]
        duplicate_of = None
        if candidate_hash is not None:
            for kept in final_candidates:
                kept_hash = kept["perceptual_hash"]
                if kept_hash is None:
                    continue
                first_ratio = candidate["aspect"]
                second_ratio = kept["aspect"]
                if first_ratio and second_ratio:
                    ratio_difference = abs(first_ratio - second_ratio) / max(
                        first_ratio, second_ratio
                    )
                    if ratio_difference > 0.08:
                        continue
                if perceptual_hash_distance(candidate_hash, kept_hash) <= 6:
                    duplicate_of = kept
                    break

        if duplicate_of is not None:
            cw, ch = candidate["dimensions"]
            kw, kh = duplicate_of["dimensions"]
            log_message(
                f"Skipped visual duplicate ({cw}×{ch}); keeping "
                f"{kw}×{kh}: {candidate['url']}",
                logger,
            )
            continue

        seen_hashes.add(content_hash)
        final_candidates.append(candidate)

    downloaded = 0
    for candidate in final_candidates:
        url = candidate["url"]
        index = candidate["index"]
        filename = None
        disposition = candidate["disposition"]
        match = re.search(
            r"""filename\*?=(?:UTF-8''|["']?)([^"';]+)""",
            disposition,
            flags=re.IGNORECASE,
        )
        if match:
            filename = unquote(match.group(1).strip())

        if not filename:
            filename = Path(unquote(urlparse(url).path)).name

        filename = re.sub(r'[<>:"/\\|?*]', "_", filename).strip(" .")
        if not filename:
            filename = f"image_{index}{candidate['extension']}"
        elif Path(filename).suffix.lower() not in IMAGE_EXTENSIONS:
            filename += candidate["extension"]

        destination = images_folder / filename
        if destination.exists():
            destination = images_folder / f"image_{index}{candidate['extension']}"

        destination.write_bytes(candidate["content"])
        downloaded += 1
        width, height = candidate["dimensions"]
        if width and height:
            log_message(
                f"Saved highest-resolution version ({width}×{height}): "
                f"{destination}",
                logger,
            )
        else:
            log_message(f"Saved (dimensions unavailable): {destination}", logger)

    skipped = len(candidates) - downloaded
    log_message(
        f"Downloaded {downloaded} image(s); skipped {skipped} smaller or duplicate "
        f"variant(s).",
        logger,
    )
    return downloaded


def get_youtube_url(url):
    """Convert supported YouTube URL formats to a standard watch URL."""
    if not url:
        return None

    parsed = urlparse(url)
    hostname = parsed.netloc.lower()
    video_id = None

    if "youtu.be" in hostname:
        video_id = parsed.path.strip("/").split("/")[0]
    elif "youtube.com" in hostname or "youtube-nocookie.com" in hostname:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [None])[0]
        else:
            match = re.match(r"/(?:embed|shorts|live)/([^/?]+)", parsed.path)
            if match:
                video_id = match.group(1)

    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    return None


def clean_post_text(post_html, base_url):
    """Clean post HTML and convert formatting into Markdown-like text."""
    soup = BeautifulSoup(post_html, "html.parser")

    remove_selectors = [
        ".meta", ".image-meta", ".image-metadata", ".poll",
        ".poll-container", ".poll-wrapper", ".poll-results",
        ".poll-info", ".poll-voters", ".poll-widget",
    ]
    for selector in remove_selectors:
        for element in soup.select(selector):
            element.decompose()

    # Replace YouTube iframes with their watch URLs; discard other embeds.
    for iframe in list(soup.find_all("iframe")):
        youtube_url = get_youtube_url(iframe.get("src", ""))
        if youtube_url:
            iframe.replace_with(youtube_url)
        else:
            iframe.decompose()

    video_selectors = [
        ".youtube-onebox", ".lazy-video-container",
        ".lazyYT", ".lazyYT-container",
    ]
    for selector in video_selectors:
        for element in list(soup.select(selector)):
            youtube_url = None
            for anchor in element.find_all("a", href=True):
                youtube_url = get_youtube_url(anchor["href"])
                if youtube_url:
                    break
            if not youtube_url:
                for child in element.find_all(True):
                    for attribute in ("src", "data-src", "href"):
                        value = child.get(attribute)
                        if value:
                            youtube_url = get_youtube_url(value)
                            if youtube_url:
                                break
                    if youtube_url:
                        break
            if youtube_url:
                element.replace_with(youtube_url)
            else:
                element.decompose()

    # Convert links. Image links and links containing images are omitted,
    # because the image itself is handled by the image downloader.
    for link in list(soup.find_all("a", href=True)):
        if link.find("img"):
            continue

        url = urljoin(base_url, link.get("href", "").strip())
        if is_image_url(url):
            link.decompose()
            continue

        parsed_url = urlparse(url)
        if parsed_url.netloc.lower() in {
            "forum.warthunder.com", "www.forum.warthunder.com"
        }:
            user_match = re.match(r"^/u/([^/?#]+)", parsed_url.path)
            if user_match:
                link.replace_with(f"@{unquote(user_match.group(1))}")
                continue

        youtube_url = get_youtube_url(url)
        if youtube_url:
            link.replace_with(youtube_url)
            continue

        if not url.startswith(("http://", "https://")):
            continue

        link_text = link.get_text(" ", strip=True) or url
        link.replace_with(f"[{link_text}]({url})")

    # Inline formatting
    for element in soup.find_all(["strong", "b"]):
        element.replace_with(f"**{element.get_text('', strip=False)}**")

    for element in soup.find_all("u"):
        element.replace_with(f"<u>{element.get_text('', strip=False)}</u>")

    # Keep heading text plain and remove all Markdown heading markers.
    for level in range(6, 0, -1):
        for heading in soup.find_all(f"h{level}"):
            heading.replace_with(
                f"\n{heading.get_text(' ', strip=True)}\n"
            )

    for element in soup.find_all(["em", "i"]):
        element.replace_with(f"*{element.get_text('', strip=False)}*")

    for element in soup.find_all(["s", "del", "strike"]):
        element.replace_with(f"~~{element.get_text('', strip=False)}~~")

    for element in list(soup.find_all("font")):
        font_size = element.get("size")
        if font_size:
            element.replace_with(
                f'<font size="{font_size}">{element.get_text("", strip=False)}</font>'
            )

    for element in list(soup.find_all(True)):
        style = element.get("style", "")
        match = re.search(r"font-size\s*:\s*([^;]+)", style, flags=re.IGNORECASE)
        if match:
            font_size = match.group(1).strip()
            element.replace_with(
                f'<span style="font-size: {font_size};">'
                f'{element.get_text("", strip=False)}</span>'
            )

    text = soup.get_text(separator="\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(lines).strip()


def create_unique_title_folder(parent_folder, title):
    """Create a unique, Windows-safe folder based on the topic title."""
    parent_folder = Path(parent_folder)
    parent_folder.mkdir(parents=True, exist_ok=True)

    folder_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(title))
    folder_name = folder_name.strip(" .") or "War Thunder Forum Post"
    if re.match(
        r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)",
        folder_name,
        flags=re.IGNORECASE,
    ):
        folder_name = f"_{folder_name}"
    folder_name = folder_name[:150].rstrip(" .")

    suffix = 1
    while True:
        candidate_name = (
            folder_name if suffix == 1 else f"{folder_name} ({suffix})"
        )
        candidate_folder = parent_folder / candidate_name
        try:
            candidate_folder.mkdir()
        except FileExistsError:
            suffix += 1
        else:
            return candidate_folder


def extract_topic(topic_url, output_folder, download_images_enabled=True,
                  logger=None, progress=None):
    """Run the extraction. This function is independent of the GUI."""
    topic_url = topic_url.strip()
    parsed_topic = urlparse(topic_url)

    if parsed_topic.scheme not in ("http", "https") or not parsed_topic.netloc:
        raise ValueError("Please enter a valid War Thunder forum topic URL.")

    if not (
        parsed_topic.netloc.lower().endswith("warthunder.com")
        and "/t/" in parsed_topic.path
    ):
        raise ValueError("That doesn't look like a valid War Thunder topic URL.")

    match = re.search(r"/t/(?:[^/]+/)?(\d+)", parsed_topic.path)
    if not match:
        raise ValueError("Could not find a topic ID in that URL.")

    topic_id = match.group(1)
    base_url = f"{parsed_topic.scheme}://{parsed_topic.netloc}"
    api_url = f"{BASE_FORUM_URL}/t/{topic_id}.json"

    output_parent = Path(output_folder)

    session = requests.Session()
    session.headers.update(HEADERS)

    log_message("Fetching forum topic...", logger)
    if progress:
        progress("Fetching topic", 10)

    try:
        response = session.get(api_url, timeout=30)
        response.raise_for_status()
        data = response.json()
    except Exception as error:
        raise RuntimeError(f"Failed to retrieve forum topic: {error}") from error

    posts = data.get("post_stream", {}).get("posts", [])
    original_post = next(
        (post for post in posts if post.get("post_number") == 1), None
    )
    if not original_post:
        raise RuntimeError("Could not find the original post.")

    log_message(
        "Using only the original topic post (post #1); replies and comments "
        "are not included.",
        logger,
    )
    post_html = original_post.get("cooked", "")
    title = data.get("title", "War Thunder Forum Post")
    output_folder = create_unique_title_folder(output_parent, title)
    images_folder = output_folder / "images"

    if download_images_enabled:
        clear_images_folder(images_folder, logger)

    log_message(f"Title: {title}", logger)
    debug_file = output_folder / "post_debug.html"
    debug_file.write_text(post_html, encoding="utf-8")
    log_message("Saved original HTML.", logger)

    if progress:
        progress("Processing post", 30)

    if download_images_enabled:
        post_soup = BeautifulSoup(post_html, "html.parser")
        image_urls = extract_image_urls(post_soup, base_url)
        log_message(f"Found {len(image_urls)} possible image URL(s).", logger)
        download_images(
            image_urls, session, images_folder, logger=logger,
            progress=lambda current, total: (
                progress(
                    f"Downloading images ({current}/{total})",
                    30 + int(45 * current / max(total, 1)),
                ) if progress else None
            ),
        )
    else:
        log_message("Image downloading is disabled in Settings.", logger)

    if progress:
        progress("Converting post text", 85)

    cleaned_text = clean_post_text(post_html, base_url)
    title_file = output_folder / "title.txt"
    post_file = output_folder / "post.txt"
    title_file.write_text(title, encoding="utf-8")
    post_file.write_text(cleaned_text, encoding="utf-8")

    log_message("--------------------------------", logger)
    log_message("Extraction complete!", logger)
    log_message(f"Title: {title_file}", logger)
    log_message(f"Post: {post_file}", logger)
    log_message(f"HTML: {debug_file}", logger)
    if download_images_enabled:
        log_message(f"Images: {images_folder}", logger)

    if progress:
        progress("Complete", 100)

    return output_folder


class WarThunderExtractorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("760x600")
        self.root.minsize(650, 500)

        self.events = queue.Queue()
        self.is_running = False
        self.settings = self.load_settings()

        self.url_var = tk.StringVar()
        self.output_var = tk.StringVar(
            value=self.settings.get("output_folder", str(DEFAULT_OUTPUT_FOLDER))
        )
        self.download_images_var = tk.BooleanVar(
            value=self.settings.get("download_images", True)
        )
        self.status_var = tk.StringVar(value="Ready")

        self.build_ui()
        self.root.after(100, self.process_events)

    def config_path(self):
        app_data = Path.home() / "AppData" / "Roaming" / "WarThunderExtractor"
        app_data.mkdir(parents=True, exist_ok=True)
        return app_data / "settings.json"

    def load_settings(self):
        try:
            path = self.config_path()
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return {}

    def save_settings(self):
        self.settings = {
            "output_folder": self.output_var.get().strip(),
            "download_images": self.download_images_var.get(),
        }
        try:
            self.config_path().write_text(
                json.dumps(self.settings, indent=2), encoding="utf-8"
            )
        except Exception as error:
            messagebox.showerror("Settings error", f"Could not save settings:\n{error}")

    def build_ui(self):
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            style.theme_use("clam")

        main = ttk.Frame(self.root, padding=18)
        main.pack(fill="both", expand=True)

        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 16))
        ttk.Label(
            header, text=f"{APP_NAME} v{APP_VERSION}",
            font=("Segoe UI", 19, "bold")
        ).pack(side="left")
        ttk.Label(
            header, text="Forum post exporter",
            foreground="#777777", font=("Segoe UI", 9)
        ).pack(side="right", pady=(8, 0))

        ttk.Label(main, text="War Thunder topic URL").pack(anchor="w")
        url_row = ttk.Frame(main)
        url_row.pack(fill="x", pady=(5, 14))
        self.url_entry = ttk.Entry(url_row, textvariable=self.url_var)
        self.url_entry.pack(side="left", fill="x", expand=True)
        self.url_entry.focus_set()

        output_frame = ttk.LabelFrame(main, text="Output", padding=10)
        output_frame.pack(fill="x", pady=(0, 14))
        output_row = ttk.Frame(output_frame)
        output_row.pack(fill="x")
        ttk.Entry(output_row, textvariable=self.output_var).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(output_row, text="Browse...", command=self.browse_output).pack(
            side="left", padx=(8, 0)
        )

        controls = ttk.Frame(main)
        controls.pack(fill="x", pady=(0, 12))
        self.extract_button = ttk.Button(
            controls, text="Extract", command=self.start_extraction
        )
        self.extract_button.pack(side="left")
        ttk.Button(
            controls, text="Open Folder", command=self.open_folder
        ).pack(side="left", padx=8)
        ttk.Button(
            controls, text="Settings", command=self.open_settings
        ).pack(side="left")

        progress_frame = ttk.Frame(main)
        progress_frame.pack(fill="x", pady=(0, 12))
        ttk.Label(progress_frame, textvariable=self.status_var).pack(anchor="w")
        self.progress_bar = ttk.Progressbar(
            progress_frame, mode="determinate", maximum=100
        )
        self.progress_bar.pack(fill="x", pady=(5, 0))

        log_frame = ttk.LabelFrame(main, text="Extraction Log", padding=8)
        log_frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            log_frame, height=14, wrap="word", state="disabled",
            font=("Consolas", 9), background="#17191c",
            foreground="#e6e6e6", insertbackground="#ffffff",
            relief="flat", padx=8, pady=8,
        )
        scrollbar = ttk.Scrollbar(
            log_frame, orient="vertical", command=self.log_text.yview
        )
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        footer = ttk.Frame(main)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Label(
            footer, text="Output: title.txt  |  post.txt  |  post_debug.html  |  images/",
            foreground="#777777", font=("Segoe UI", 8)
        ).pack(anchor="w")

    def append_log(self, message):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", str(message) + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def browse_output(self):
        selected = filedialog.askdirectory(
            title="Choose output folder",
            initialdir=self.output_var.get() or str(Path.home()),
        )
        if selected:
            self.output_var.set(selected)
            self.save_settings()

    def open_folder(self):
        folder = Path(self.output_var.get()).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            import os
            os.startfile(str(folder))
        except Exception as error:
            messagebox.showerror("Open folder", f"Could not open folder:\n{error}")

    def open_settings(self):
        window = tk.Toplevel(self.root)
        window.title("Settings")
        window.resizable(False, False)
        window.transient(self.root)
        window.grab_set()

        frame = ttk.Frame(window, padding=18)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Output folder").pack(anchor="w")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(5, 14))
        entry = ttk.Entry(row, textvariable=self.output_var, width=52)
        entry.pack(side="left", fill="x", expand=True)
        ttk.Button(
            row, text="Browse...",
            command=lambda: self.browse_output()
        ).pack(side="left", padx=(7, 0))

        ttk.Checkbutton(
            frame,
            text="Download images and clear the previous images folder at the start",
            variable=self.download_images_var,
        ).pack(anchor="w", pady=(0, 16))

        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(
            buttons, text="Save",
            command=lambda: (self.save_settings(), window.destroy())
        ).pack(side="right")
        ttk.Button(
            buttons, text="Cancel", command=window.destroy
        ).pack(side="right", padx=8)

    def start_extraction(self):
        if self.is_running:
            return

        topic_url = self.url_var.get().strip()
        if not topic_url:
            messagebox.showwarning("Missing URL", "Please paste a War Thunder topic URL.")
            self.url_entry.focus_set()
            return

        output_folder = self.output_var.get().strip()
        if not output_folder:
            messagebox.showwarning("Missing output folder", "Please choose an output folder.")
            return

        self.save_settings()
        self.is_running = True
        self.extract_button.configure(state="disabled")
        self.progress_bar["value"] = 0
        self.status_var.set("Starting extraction...")
        self.append_log("")
        self.append_log("Starting extraction...")

        worker = threading.Thread(
            target=self.extraction_worker,
            args=(topic_url, Path(output_folder), self.download_images_var.get()),
            daemon=True,
        )
        worker.start()

    def extraction_worker(self, topic_url, output_folder, download_images_enabled):
        try:
            result_folder = extract_topic(
                topic_url,
                output_folder,
                download_images_enabled=download_images_enabled,
                logger=lambda message: self.events.put(("log", message)),
                progress=lambda status, value: self.events.put(
                    ("progress", status, value)
                ),
            )
            self.events.put(("finished", True, str(result_folder)))
        except Exception as error:
            self.events.put(("log", f"ERROR: {error}"))
            self.events.put(("finished", False, str(error)))

    def process_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "log":
                    self.append_log(event[1])
                elif event[0] == "progress":
                    self.status_var.set(event[1])
                    self.progress_bar["value"] = event[2]
                elif event[0] == "finished":
                    success, detail = event[1], event[2]
                    self.is_running = False
                    self.extract_button.configure(state="normal")
                    if success:
                        self.status_var.set("Extraction complete")
                        messagebox.showinfo(
                            "Extraction complete",
                            f"Your files were saved to:\n{detail}",
                        )
                    else:
                        self.status_var.set("Extraction failed")
                        messagebox.showerror("Extraction failed", detail)
        except queue.Empty:
            pass
        self.root.after(100, self.process_events)


def main():
    root = tk.Tk()
    WarThunderExtractorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
