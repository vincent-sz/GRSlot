# GRSlot User Guide

[简体中文](guide.md) · English

GRSlot Studio Lite runs in your local browser to manage film presets, the six Golden Slots, and custom sRGB LUT fitting. Pick from the 56 included presets (including the new `LinksLumi 400`) or drop in your own sRGB `.cube` files (up to 101 selected films per firmware), edit names, categories, icons, and notes, and build firmware locally or validate the saved project JSON with an agent.

**Build local firmware (`fwdc239b.bin`) with the bundled open-source presets first, then customize your film selection, six Golden Slots, icons, or sRGB `.cube` LUTs in Studio Lite.** For your first run, follow the [repository quick start](../README.md#第一次使用). Studio Lite supports the bundled 56 presets, custom slot assignments, custom names/categories/icons, sRGB `.cube` auto-fitting (with single-frame swipe/toggle preview), and isolated local projects. Standard GR III 2.10 builds also include 5-mode Aspect Frame / JPEG-only center crop (via ADJ Crop: `3:2`, `40mm`, `4:3`, `65:24`, `1:1`), a `GRSlot+ → Film Recipes` shortcut (auto-focusing the camera's live active shooting slot with full-width multi-page note flipping), White HDF / Red 800T & Black Mist (`1/8`, `1/4`, `1/2`, mutually exclusive with HDF) software highlight simulation (JPEG-only, RAW untouched), an in-camera RAW Development `Fn` left-centered overlay panel (stacking 5-mode crop + 10-mode filters with real-time preview and JPG export), Playback DISP Page 1 aspect/filter display with phone-visible EXIF ImageDescription (active film name, aspect ratio, and filter), and an automatic local preflight safety gate (`preflight_gate.py`, including RAW post-processing and Playback/EXIF regression verification). See [Studio Lite Local API](../studio-lite/API.md) and [Build status](../references/build-status.md).

## 1. See the camera menus and film icons

![Six Golden Slots on the GRSlot menu](images/six-slots.png)

[Simplified Chinese menu overview · 6 screens](images/menu-overview-zh-cn.png) · [Legacy English overview · 12 screens](images/menu-overview-en.png)

![Six film icons from the camera menu](images/film-icon-gallery.png)

The Simplified Chinese menu previews are real ARM offline renders of the bundled **59-preset** firmware (note: GRSlot+ now has a 5-item main menu adding Black Mist, and in-camera RAW Development supports pressing `Fn` to open the left-centered post-processing panel). The menu displays the film name and icon assigned to each slot.

## 2. Select films and assign the six slots

On macOS with Python 3.9 or newer, double-click `studio-lite/启动 Studio.command`, or run this from the repository root:

```bash
python3 -B studio-lite/app.py
```

Pick a category on the left, tick the films you want in the center, then assign Golden Slots 1 through 6 in the right pane. Each slot must use a selected film. You can reuse a film in more than one slot.

![Studio Lite showing six selected films and six assigned slots](images/studio-lite/six-slots.png)

Open a film card to edit its details. Use **更换图标** (Replace icon) to import an image, or **自定义图标** (Customize icon) to edit the lettering and colors. Notes such as “5500K, good for street photography in sunlight” are saved in full in the local project. Freeform notes have yet to be validated for display on the camera.

![Studio Lite custom icon editor](images/studio-lite/icon-editor.png)

The six assignments are **defaults**. A camera already running GRSlot may retain its saved assignments until you use the corresponding **Restore Defaults** option.

## 3. Save the project, build locally, or hand it to an agent

Click **保存项目** (Save Project) in the top right. If Apple Command Line Tools and Unicorn 2.1.4 are available on this Mac, you can also click **生成固件** (Build Firmware) directly in Studio Lite, drop in your own official **GR III 2.10** (`fwdc239b.bin`) or experimental **GR IIIx 1.60** (`fwdc243b.bin`), and download the locally built and verified firmware without uploading anything.

To validate or build through a local agent instead, click **复制路径** (Copy Path) to copy the `project.json` path and provide the path to your official firmware file or folder. Check the camera's model and firmware version on the body first; stop if it is newer than GR III 2.10 or GR IIIx 1.60 (such as GR IIIx 1.71, which cannot be downgraded). [Requirements and risks](../references/usage-and-risk.md)

Copy this prompt to your agent:

> Follow the GRSlot SKILL.md to validate my Studio Lite project. The project JSON is at [local path], and the original firmware 2.10 for my standard GR III is at [local path]. Show my selected films, six Golden Slot assignments, icons and notes, then report the validation results.

The agent can run this from the repository root:

```bash
python3 -B studio-lite/check_project.py \
  --project /absolute/project.json \
  --firmware /absolute/official-folder
```

The result lists `slots` in order from 1 to 6. The `selected` list includes film UIDs, display names, categories, notes and icon hashes. Use `project_sha256` to identify the checked JSON. `PASS_STUDIO_PROJECT_ONLY` means the project, film assets and official input passed the preparation checks.

## 4. Optional: use your own fitted LUT

On your first run, use the included open-source film presets to select films, assign the six slots, and save a project. If you want to run the full desktop validation, use that project first. Import your own presets once that workflow works on your computer.

Import an authorized sRGB .cube in Studio Lite, compare the OwnFit preview and save the project. To configure bundled films and slots offline, run the following commands.

```bash
python3 scripts/prepare_library.py --select 5 8 9 --slots 5 8 9 5 8 9 --output /absolute/prepared-library
python3 -B studio-lite/app.py --library /absolute/prepared-library/library.json
```

After saving, give the agent the same local film library along with the project JSON and official input. Add `--library /absolute/prepared-library/library.json` to the validation command. Studio checks the library fingerprint because a UID alone cannot restore a custom LUT's fitted parameters.
