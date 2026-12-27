# 🎬 Sub SRT Tool

Make accurate `.srt` subtitles from any video, on your own PC. Powered by [faster-whisper](https://github.com/SYSTRAN/faster-whisper), with NVIDIA GPU acceleration and a browser interface.

## ✨ Features
- Browse drives and folders in the browser, with file sizes
- Pick which audio track to transcribe
- Subtitles in the spoken language, in English, or both
- Very large videos: nothing is uploaded or copied, audio is processed in 10 minute pieces
- Portable: Python, libraries and models stay inside this folder

## 💻 Requirements
- Windows 10 or 11
- NVIDIA GPU with an up to date driver (built for RTX 4050 6 GB; CPU mode also available)
- Internet for the first run, and several GB of free space

## 🚀 Install
**One line, no Git needed.** Open `cmd` in the folder you want and run:

```
powershell -c "irm https://raw.githubusercontent.com/aranashifter/sub-srt-tool/main/install.ps1 | iex"
```

**Or with Git:**
Open `cmd` in any folder and run:

```
git clone https://github.com/aranashifter/sub-srt-tool.git
cd sub-srt-tool
START.bat
```

Next time, just double-click **START.bat**. The browser opens automatically.

## 📝 How to use
1. Select a video.
2. Choose the audio track, spoken language and subtitle type.
3. Click **Create subtitles**.

The `.srt` file is saved beside the video (or in `output/` if that location is read-only).

## 🇧🇩 বাংলায়
যেকোনো ফোল্ডারে `cmd` খুলে উপরের তিনটি কমান্ড দিন। পরের বার শুধু `START.bat` এ ডাবল ক্লিক করুন। মুছতে চাইলে পুরো ফোল্ডারটি ডিলিট করুন।

## ⚠️ Limitations
- Translation is to English only.
- Accuracy drops with noise, music or strong dialects. Please review important subtitles.

## 🗑️ Uninstall
Close the window and delete the folder.

## 📄 License
MIT
