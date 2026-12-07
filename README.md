# War Thunder Extractor

Extract the original post from a War Thunder forum topic and save it to your computer, with optional image downloads.

[![Latest Release](https://img.shields.io/github/v/release/ThatzOriginal/WarThunderExtractor?display_name=tag)](https://github.com/ThatzOriginal/WarThunderExtractor/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**[Download the latest Windows app](https://github.com/ThatzOriginal/WarThunderExtractor/releases/latest)**

## Features

- Extracts the topic's original post (post #1); replies are not included.
- Saves the post as readable text and preserves its original HTML.
- Optionally downloads post images, preferring higher-resolution variants and detecting resized or recompressed duplicates.
- Provides a desktop interface with progress, a live log, output-folder settings, and an **Open Folder** button.

## Use the Windows app

1. Download `WarThunderExtractor.exe` from [Releases](https://github.com/ThatzOriginal/WarThunderExtractor/releases/latest).
2. Run the app. No separate Python installation is needed.
3. Paste a War Thunder forum topic URL and choose an output folder. Each extraction is saved in its own subfolder named after the topic.
4. Choose whether to download images in **Settings**, then select **Extract**.

Windows-invalid characters in titles are replaced with underscores. If you extract the same topic more than once, the app adds a number to the next folder name, such as `Topic Title (2)`.

## Output files

The selected output folder contains one subfolder per extraction:

```text
<selected output folder>/
└── <topic title>/
    ├── title.txt        Topic title
    ├── post.txt         Original post converted to readable text
    ├── post_debug.html  Original post HTML
    └── images/          Downloaded images (if enabled)
```

## Run from source

Requires Python on Windows.

```powershell
py -m pip install -r requirements.txt
py WarThunderExtractor.py
```

## Build the Windows executable

```powershell
py -m pip install -r requirements.txt
py -m pip install pyinstaller
py -m PyInstaller --clean --noconfirm --onefile --windowed --name WarThunderExtractor WarThunderExtractor.py
```

The executable is created at `dist\WarThunderExtractor.exe`.

## License

This project is licensed under the [MIT License](LICENSE).
