# War Thunder Extractor
Developed by: [Thatz](https://forum.warthunder.com/u/Thatz) (WT Forum Profile)

Extracts a post from the WarThunder Forums and saves the content and Images to your computer.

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
3. Paste a War Thunder forum topic URL and choose an output folder.

> **Note:** Make sure to pay attention to the url and not include second set of /# as then you will get the comment instead. Example: https://forum.warthunder.com/t/rules-guidelines-tips-for-creating-suggestions-check-before-creating-a-new-suggestion/411/10 do not include the <ins> /10 </ins>

5. Choose whether to download images in **Settings**, then select **Extract**.

> **Note:** When image downloading is enabled, the app clears the output folder's existing `images` subfolder before downloading.

## Output files

The selected output folder contains:

```text
title.txt        Topic title
post.txt         Original post converted to readable text
post_debug.html  Original post HTML
images/          Downloaded images (if enabled)
```

## Issues
Feel free to report issues here or on the [WT CAN Research Community Discord](https://discord.gg/YbkXDD8S3E)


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
