# Copyright and attribution notices

Copyright (C) 2026 MaaUma contributors, for original additions and modifications.

MaaUma Base is based on the ordinary MaaUma 0.4.5 client and the upstream projects listed below. Original copyright and license notices in source files remain in effect.

The MaaUma contributors' original additions and modifications are made available under version 3 of the GNU General Public License, as authorized for this source publication. The MFAAvalonia-derived GUI is distributed under the same GPLv3 framework. This statement does not replace the independent licenses of third-party components or grant rights in external game resources, datasets, fonts or model files.

## Upstream source projects

| Source in this repository | Origin and attribution | License copy |
| --- | --- | --- |
| `gui/MFAAvalonia`, `gui/LazyStaticGenerator` | [MaaXYZ/MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) and its contributors; preserve individual source notices | [GPLv3](licenses/MFAAvalonia-GPL-3.0.txt), also the root `LICENSE` |
| `gui/SukiUI` | [kikipoulet/SukiUI](https://github.com/kikipoulet/SukiUI), Copyright (c) 2022 kikipoulet | [MIT](licenses/SukiUI-MIT.txt) |
| `gui/Markdown.Avalonia`, `gui/Markdown.Avalonia.Tight` and the Markdown extension/ColorDocument/ColorTextBlock projects | [whistyun/Markdown.Avalonia](https://github.com/whistyun/Markdown.Avalonia), including the attributions below | [MIT](licenses/Markdown.Avalonia-MIT.txt) |

The copied Markdown project metadata preserves these additional attributions:

- Markdown.Avalonia / Tight: Copyright (c) 2010 Bevan Arps, 2020 whistyun; contributor metadata also names Fox.
- Markdown.Avalonia.Html: © Simon Baynes 2013; whistyun 2023.
- Markdown.Avalonia.Svg: Copyright (c) 2023 grifsun, whistyun.
- Markdown.Avalonia.SyntaxHigh: Copyright (c) 2021 whistyun.
- ColorDocument.Avalonia: Copyright (c) 2024 whistyun; contributor metadata names Bevan Arps (original) and whistyun.
- ColorTextBlock.Avalonia: Copyright (c) 2020 whistyun.

## MaaUma changes

Source export and adaptation date: **2026-10-16**. The ordinary 0.4.5 source was reorganized into an independent build layout. Changes include ordinary-client UI and update workflows, local credential-helper integration, parent-library/planner integration, code-based branding, system-font use, relative project references, source/build tools and exclusion of local user-specific inputs. The Suki side-menu footer collection isolation and GUI icon rendering adaptations are retained. See [SOURCE-ORIGIN.json](SOURCE-ORIGIN.json) and [docs/PROVENANCE.md](docs/PROVENANCE.md).

## Restored dependencies and external payloads

MaaFramework and its bindings are dependencies governed by LGPLv3; a reference copy is in [licenses/MaaFramework-LGPL-3.0.md](licenses/MaaFramework-LGPL-3.0.md). Other dependencies restored from NuGet or Python packages retain their own licenses and notices. Their declarations are in the project files and `requirements.txt`; they are not relicensed merely by being used here.

Prebuilt Python/.NET/OCR runtimes, DirectML, game resources, OCR weights and datasets are not part of this source export. A separately assembled binary distribution must preserve the terms and notices applying to every included dependency. In particular, MaaFramework's LGPL does not cover Microsoft's independently distributed DirectML binary.

Official license downloads and checksums are recorded in [licenses/ORIGINS.json](licenses/ORIGINS.json).

### Outfit illustrations

The Windows package displays outfit illustrations from the Uma Musume BWIKI (https://wiki.biligame.com/umamusume/). The illustrations are game assets and remain the property of their respective rights holders. They are excluded from this source archive and its code license. See the public package manifest for the per-outfit source pages.

### Race calendar

The Windows GUI uses Simplified Chinese game race-title images from a local reference collection, indexed by event number. The corresponding [BWIKI race calendar](https://wiki.biligame.com/umamusume/简中比赛) also lists the event titles. This artwork belongs to the respective rights holders and is excluded from the source archive and its code license. The separate build input is identified in release/runtime-inputs.json.

### UmaAi UAF score table

The N1 parent and ace strategies each include a JSON transcription of the 2,801 entries of
[FiveStatusFinalScore in UmaAi](https://github.com/hzyhhzy/UmaAi/blob/5c310ddc3d4acccfdfbc6b94c2e53aa64907b33d/UmaSimulator/GameDatabase/GameConstants.cpp#L176).
See the [upstream MIT license](licenses/UmaAi-UAF-LICENSE.txt).

## Positioning, scope and disclaimer

MaaUma is an unofficial, free, open-source daily-relief tool and is not affiliated with Cygames, bilibili, or the game rightsholders. It operates strictly through external screen capture and simulated ordinary taps (no packet capture, memory reading/writing, injection, hooking, or root required) using transparent local rule-based scoring (no neural/RL black-box model or runtime MCTS). Use is voluntary and at the user's own risk; see [DISCLAIMER.md](DISCLAIMER.md) for the full project positioning, community guidelines, and disclaimer.
