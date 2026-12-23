# scripts

Helpers called from `bashrc.d`, not part of the role installer.

| File                                       | Used by                                          |
| ------------------------------------------ | ------------------------------------------------ |
| `ffmpeg.py` + `ffmpeg_tools/`              | `bashrc.d/ffmpeg.bashrc`                         |
| `config/jellyfin.job.example`              | `ffmpeg-jellyfin-init` / sort                    |
| `dictation.py`                             | `bashrc.d/ai.bashrc` (`ai-dictate`)              |
| `mc_mod_downloader.py` + `mc_modlist.conf` | `bashrc.d/minecraft.bashrc`                      |
| `config/podcast-downloader.json`           | `bashrc.d/podcast.bashrc`                        |
| `vikunja.py`                               | `bashrc.d/vikunja.bashrc` (`vk-list`, `vk-done`) |
| `install-omp.sh`                           | `setup/modules/common/install-oh-my-posh.sh`     |

`ffmpeg.py` is the CLI. Implementation is under `ffmpeg_tools/`.
The bash functions are wrappers; `ffmpeg.py --help` and the comments
above each function in `bashrc.d/ffmpeg.bashrc` have examples.

Jellyfin sorting uses a `jellyfin.job` text file next to the rip. Init
lists videos in the working directory and in its folders. `encode: crop`
in that job runs the standard cropdetect encode before the move.
`encode: none` leaves each source where it is. The library tag is
`Title (YEAR) {tvdb-…|tmdb-…|imdb-tt…}`,
either as `title:` or as `title:` / `year:` / `id:`. That tag is the
folder and the front of each episode or feature filename. A TV line
with an empty source (`| Episode Title`) keeps the episode number and
skips the file. A DVD title that joined two episodes takes a count
(`SOURCE | First & Second | 2`) and is named `s01e01-e02`. The next
line starts after that span. `ffmpeg-jellyfin-sort` prints the moves and asks before
moving. Override the library root with `JELLYFIN_MEDIA_ROOT` (default
`/home/dragon/network/storage/Media`).

These expect a working Python user environment from the workstation
`install-python-dev` module (`poetry`, `requests`, and friends).
DVD helpers also need `dvdauthor` and `mkisofs` from
`install-ffmpeg-tools`.
