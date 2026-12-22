# Flash LoRA Studio changelog

This project currently publishes changes on [main](https://github.com/ThuGie/Flash-LoRA-Studio/commits/main/). Entries use commit dates and links to the exact changes. The newest changes come first.

**Updating an existing installation** — Back up your datasets, projects and logs. Restart Studio after updating. If your installation predates the December 18 training text checks, rerun `Setup.bat` to install the Studio tokenizer dependencies. Optional models are managed in **Settings** and **Tools → Updates**.

[December 20](#2026-12-20) · [December 19](#2026-12-19) · [December 18](#2026-12-18) · [December 17](#2026-12-17) · [December 16](#2026-12-16)

## 2026-12-22

- Added a per-song Flash plan description override with optional score and music prompt replacement, validation and preset support.

- Added optional Vulkan FP16 for the Flash LM, with local conversion that matches the Transformers loop-state table. The staged PyTorch DiT and decoder stay in use. Transformers remains the default.
- Added live Flash preview with manual playback and a whole-song switch. Both modes retain the normal Library export.
- Added browser defaults and per-song settings for the LM backend, live audio and audio worker VRAM budget.

## 2026-12-20

### Flash 0.3.2 and Studio workbench · [`311da4e`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/311da4e6763467765f82e09af017acfc4cbaf3e6)

**Upgrade** Close Studio and run `Setup.bat` once. The installer pins [Flash v0.3.2](https://github.com/ACE-Music/ACE-Music-V1-Flash/releases/tag/v0.3.2) and applies the Studio integration patches. Keep a backup of local engine edits.

- **Generate** Choose Flash, direct YuE2 or both. Direct YuE2 skips the Flash audio model. Pick 8, 12, 16, 24 or 32 synthesis steps. Flash guidance is fixed at the supported value of 1 so an invalid value cannot waste an LM pass.
- **Library** Render another copy from a saved Flash session, compare randomized A/B tracks and match playback levels. Original audio stays unchanged. MP3 export applies to both outputs.
- **Song editor** Arrange sections, review prompt length and conflicting voice directions, preview ABC notation offline and export the staff as SVG. Use supported ABC headers to populate arrangement settings.
- **Datasets** Preview language, vocal description and caption changes for the whole dataset. Undo the latest batch while the dataset is unchanged. Instrumental tracks skip voice and language updates.
- **Training** Added optional fused and 8-bit AdamW, EMA exports for standard LM LoRA, experimental loss-based LR adjustment and gradient-based rank selection. Factored LoHa and LoKr export LoRA matrices. DoRA requires the Studio PyTorch loader. These are experimental options with no promised quality gain.
- **Hardware** Extended LM benchmarks compare cache reuse and loss chunks with loss checks. The training screen reports measured memory for matching trials. Settings offers optional optimizer and LvW correction downloads.
- **Monitor** Added a smoothed curve alongside raw loss, recent retry count, throughput, peak reserved memory and YuE2 synthesis progress.
- **Maintenance** Included the workbench JavaScript in the release, separated retake and code replay paths, tested adapter export and reload, and refreshed demo screenshots.


### Training elapsed time · [`d241024`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/d241024a4e7cc712927b8c3c4f27d1d11fe150d2)

- Monitor shows a live hours, minutes and seconds timer beside the remaining phase estimate. The clock includes training and refit, uses saved timestamps after reload and stops for historical runs.

### Sidebar task progress · [`cfb3227`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/cfb3227a4a6214101a67652b8b0ce228f8d2803c)

- Follow the active task above GPU usage from any desktop page. Select the card to open Monitor → Live.
- Show training and refit steps separately, plus rendering, YuE2 synthesis, stem extraction and download progress. Use an indeterminate bar when a stage has no measured total.

### Flash dataset captions · [`46ae46e`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/46ae46e4b11b7c7ea65db44592bd3c50f913e067)

- Preview the combined caption in Datasets as you edit. Remove repeated voice prefixes from training copies.
- Read vocal_description from matching text files. Check language codes, missing voice cues and unbracketed lyric headings in Dataset audit.
- Added a bilingual labeling tip, a sample text file and regression tests.

### YuE2 Library labels · [`861848c`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/861848c78a8f0be0131b81faf18e8690709c0851)

- Store YuE2 as the renderer and retain the original DiT separately for Use Flash settings. Older YuE2 copies still display correctly.

### YuE2 memory fix · [`2cfd108`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/2cfd1086a1983b624495db13ac54c0f577a73e89)

- Process attention queries in blocks and offload unused output weights. Verified a 3,996-code render through all 16 synthesis steps and stereo decoding on an 11 GB RTX 2080 Ti.
- Show synthesis progress in Monitor. Library identifies the original LM and distinguishes YuE2 playback from the source Flash DiT settings.

### Installation progress · [`eb13de7`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/eb13de7a7f8727113227d092d5f830d1cba6bc91)

- Show a progress banner across Studio during optional component installation. Refresh every two seconds while installing.
- Show combined YuE2 model file progress in MiB and percent, then display package installation and runtime checks separately.

### Dashboard and experimental YuE2 rendering · [`4aa89a8`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/4aa89a85cc4ba5bf2cc13960d0889102d361dc7c)

- Monitor splits Live, Queue and Log. Active rendering takes priority over past training metrics. The queue tab shows waiting jobs and hold status.
- Beginner mode adds page guidance and hides secondary metrics. Advanced restores the controls without resetting values.
- Settings saves the start page, new song length, MP3 preference, theme and accent in the browser. Charts follow the color scheme.
- Install YuE2 from Settings to render retained Flash codes into a separate Library WAV. The experimental renderer uses a dedicated dependency directory and checksum-verified model assets. Full audio output still needs hardware validation.
- Updated the README and all eight screenshots with demo data.

### Faster Library browsing · [`2b999c9`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/2b999c9a73d890baac766467b92ecea3d388fbc8)

- Scan each song directory once and reuse training configuration while listing adapters.
- Display eight songs initially, load more on demand and defer settings details until opened. Search and playlists still use the full collection.
- Guard against late responses overwriting a different page. Added a Library screenshot to the README.

### Active and archived training runs · [`70850e3`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/70850e331220000a63959d9229c4934fbe000009)

- **Fixed** — Monitor previously listed every saved project alongside usable adapters. It now opens on **Active** and selects a current run instead of defaulting to the oldest record.
- **Added** — **Archived** lists records without retained weights or resume state. Queued and running training jobs stay active while they prepare their first checkpoint. Both views show a count.
- **Added** — **Restore settings** opens a new Training draft using the saved dataset, target, tokenizer, training options, trigger and sample text where available. Review the proposed copy name and settings before queueing. The source run stays unchanged.
- **Added** — **Delete history** asks for the exact archived run name. It removes the training record, run settings, event logs and matching training queue history. It preserves source datasets, generated audio and weights. Active runs are protected.
- **Changed** — Archived runs no longer offer Resume. Existing historical records remain available until explicitly deleted. The Studio updater now links to this changelog.

### Model update notifications and rollback · [`000e4a5`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/000e4a57fecc59123df46689bbc9f7c72dca0192)

- **Added** — Studio checks installed King Balance, King Diverse, Luni, LvW, Hissyfilter and MS2 models when the page opens and every six hours while open. The header opens the update list. Desktop notifications are optional.
- **Fixed** — A newer repository revision could look like a model upgrade even when the installed weights were identical. Studio compares the specific weight files and distinguishes changed weights, unchanged weights and releases needing compatibility review.
- **Added** — Update compatible safetensors from **Tools → Updates** with the queue idle. Studio checks the revision, free space, SHA-256, tensor names, shapes and data types before activating an update. Downloaded community code is excluded.
- **Added** — Restore the tested version, remove inactive copies in Storage or dismiss a specific revision. Future revisions can still trigger alerts.
- **Compatibility** — Updated encoders use revision-specific training caches. The optional Apple MLX refinement in LvW does not change the NVIDIA renderer.

### Training diagnostics, Studio tools and persistent playback · [`721d479`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/721d479c9dd8627441a7ecf6c09116760c281d83)

#### Training and datasets

- **Added** — Dataset audit checks duplicate hashes, near-peak samples, quiet edges, missing text and lyric density. Existing captions, language tags and Analyzer results inform editable vocal and language groups.
- **Added** — Trim quiet edges on training copies, rotate alternate LM captions and balance draws by vocal group or language. Reviewed aligned clips retain their timing. Smaller groups can receive extra draws.
- **Added** — Choose Adam or AdamW and target attention, MLP or all supported LM projections. Set minimum validation improvement and disable LM early stopping with zero patience.
- **Added** — A three-trial LM search compares the selected learning rate, half that rate and an alternate rank. Use one tokenizer and a held-out split. Trials run for up to three epochs without refit or listening samples.
- **Added** — Compare installed tokenizers on up to three training tracks using frozen LM music-token loss. This measures predictability for those inputs. Listening remains necessary to assess sound quality.
- **Changed** — The training preview shows estimated exposure and dose. New LM and DiT runs record draws, audio seconds and applied learning rates. Reports distinguish measured updates from estimates for older projects and separate refit from the first pass.
- **Added** — Reports show validation history, best held-out epoch, peak memory, gradient overflows, trial rankings and scheduled listening samples. New sample measurements include duration, peak, RMS and quiet fraction. Save JSON or print to PDF.
- **Added** — Save recipes in the browser, share run settings and browse [example recipes](recipes/). Inspect adapter headers and combine two compatible native LM adapters into a separate file. Mixing requires matching modules and a combined rank of 256 or less.

#### Studio and Library

- **Added** — Beginner and Expert views hide or reveal advanced controls while retaining their values.
- **Added** — Favorites, ratings, tags, playlists and related versions for batches, retakes and reused settings. Play matching songs continuously or keep a song playing across pages.
- **Added** — Reorder, schedule, duplicate and retry jobs. Overnight controls include a disk reserve, a single retry for eligible failed generations and optional shutdown after successful completion. Restarting the server disarms shutdown.
- **Added** — Hardware tools check CUDA precision support and benchmark short Flash and optional LvW generations. Training benchmark recommendations account for optimizer, target modules and encoder.
- **Added** — Storage displays local file usage and offers confirmed removal of selected model files, caches, checkpoints or resume state. Removing resume state prevents continuation.
- **Added** — Check supported Hugging Face revisions and discover tagged community releases. Official HTTPS Git clones can preview changes, fast-forward and roll back tracked code. Restart Studio after changing revisions.
- **Guide** — See [Studio tools](docs/studio-tools.md) for calculation details, limitations and recovery behavior.

## 2026-12-19

### Covers, retakes, comparisons and exports · [`615ae32`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/615ae3257b44c90b8a6be0d63892457353f36f96)

- **Added** — Use **Generate → Cover & score editor** with the original Flash LM. Import reference audio into a dedicated dataset, extract scores with optional SheetSage2, reuse saved scores or import and export ABC.
- **Added** — Edit the score, transpose the arrangement or shift a labeled vocal line by octaves. Studio checks score structure before queueing. Clear BPM, key and meter overrides to inherit the score values.
- **Added** — **Retake from playhead** keeps the opening and generates a new ending with a new seed. Studio checks the original LM adapter digest. Retakes need the saved audio cursor, session files and original models.
- **Added** — Queue up to 12 consecutive seeds or compare the base, LM alone, DiT alone and both with the same prompt and seed. Separate temperatures control planning, score writing and music sampling.
- **Added** — Search Library by title, lyrics, style or model. Switch between two songs at the same playback position. Download original or filtered audio as WAV, MP3 or 24-bit FLAC.
- **Changed** — Training review includes prepared duration, training and validation counts, distinct captions, rank, alpha, epochs and learning rate.
- **Limitations** — King models cannot follow ABC. Splitting lyrics into separate songs cannot be combined with score following or a comparison batch. See the [feature review](docs/feature-review.md).

## 2026-12-18

### Training text limits and aligned clips · [`1d88275`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/1d882756592cccb234d2449fb2c021ed1cd86a48)

- **Fixed** — Training review checks the selected LM and DiT targets independently, including trigger text and sequence limits. Dataset editing shows LM character counts and DiT token counts.
- **Changed** — Studio cleans whitespace in training copies. New DiT training supports up to 512 prompt tokens and 2,048 lyric tokens. Larger inputs may require more VRAM.
- **Added** — Approved Analyzer timings allow long recordings to be split into matching audio and lyric clips. Clips inherit their source track’s training or validation assignment.
- **Changed** — Unaligned LM excerpts omit unsynchronized lyrics. Explicitly enable the oversized-lyrics fallback if accurate alignment is unavailable. Original recordings and text stay intact.
- **Upgrade** — Rerun `Setup.bat` for the additional tokenizer dependencies.

### Generate redesign and portable settings · [`eed7dc2`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/eed7dc20aa391a402ca9cd231cbb1262348d7714)

- **Added** — Genre presets populate editable BPM and key fields. Custom settings remain available. Insert song sections and review prompt length while writing.
- **Added** — Estimate duration from lyric length and vocal pace. Split long lyrics into independent performances and review the batch before queueing.
- **Added** — Export and import JSON settings on Generate and Training. Song text, sample text and trigger phrases are optional. Model references require corresponding local files.
- **Changed** — Reorganized song, arrangement, model and sampling controls and expanded contextual help across the dashboard.

## 2026-12-17

### Independent model choices and accessible help · [`2909364`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/290936417a0713e206c33390a0d288e0a52a98a3)

- **Changed** — Generate distinguishes the LM adapter from the DiT renderer. The summary shows both choices so users can verify a base, single-adapter or combined render.
- **Added** — Hover tips and keyboard- and touch-accessible help explain controls and incompatible options.

### Shared GPU queue, song titles and optional renderers · [`8cac6c7`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/8cac6c7afea80ed87541959a698b09c06a6b1265)

- **Added** — Generation and training share a serial GPU queue. Monitor shows the running job, waiting order and recent outcomes. Move or remove waiting songs and hold the next job without interrupting the current one.
- **Added** — Enter a song title before generation or rename a Library item. Downloads use the title. Save a 320 kbps MP3 alongside the WAV.
- **Added** — Luni Studio supplies an optional SpecEncoder 4096 for DiT training and SpecRefiner for audio filtering.
- **Added** — LvW Music f4 provides four-step Euler previews. It replaces the DiT renderer for that generation and can be used with an LM LoRA.

### King language models · [`651f0a8`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/651f0a888d3eaa4c6cb15ec8c42ff4346d5eeaf1)

- **Added** — Install King Balance Preview or King Diverse Preview and choose the generation LM independently of the LM LoRA and DiT.
- **Compatibility** — King generates without ABC score writing. Original Flash remains available for score-based workflows. Training uses the original base.

### Generation and filtering progress · [`547122e`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/547122eee7d224a8702eadb192a8b9ef23c6e638)

- **Added** — Monitor shows model loading, music-token generation, rendering and filtering progress, with token speed and estimated remaining time when enough timing data is available.
- **Changed** — The dashboard follows the current type of work instead of showing training statistics during a render.

### MS2 and Hissyfilter · [`886f79b`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/886f79b1447b7b62f9c73b4d91367e273d3670d8)

- **Added** — Select the optional MS2 latent encoder for DiT training. Encoder-specific caching keeps its training latents separate.
- **Added** — Apply Hissyfilter at selectable strengths to new renders or existing Library WAVs. Compare filtered versions against the preserved original.

### Optional components in Settings · [`9d3ce54`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/9d3ce549b221495d57f35d81c95fd264a5516773)

- **Changed** — Stem separation, vocal analysis and score extraction can be installed from the browser while the queue is idle. Separate optional batch installers are no longer required.
- **Added** — Installation status and download information for BS-RoFormer, HDemucs, alignment and speaker tools, SheetSage2-Refined and automatic captioning. Score extraction requires non-commercial use confirmation.

## 2026-12-16

### Training phase visibility · [`8b4790d`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/8b4790df6527c525067e6be205baf3f2e717e086)

- **Fixed** — Validation and all-song refit history remain visible together when the second phase starts.
- **Added** — Live step and epoch loss charts distinguish training, held-out validation and refit data.

### Training estimates and live epoch loss · [`9170ae3`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/9170ae3af660c3146ce15b48193510dc7982afa7)

- **Fixed** — Remaining time follows the active training phase. The epoch chart can show the current partial epoch while work is still in progress.

### Initial public release · [`94388b8`](https://github.com/ThuGie/Flash-LoRA-Studio/commit/94388b83fb3d2bd359935a491722547378cb2008)

- **Added** — Local Windows setup, isolated Python environments, model and tokenizer downloads, CUDA checks and a browser dashboard.
- **Added** — Import audio, edit captions and lyrics, assign training and validation tracks and prepare dataset snapshots.
- **Added** — Train an LM LoRA, a DiT LoRA or both in sequence. Choose HoppouAI LM, HoppouAI v1, Wannabe V3 or multiple tokenizers. Configure rank, learning rate, checkpointing, validation and LM listening samples.
- **Added** — Benchmark full and adaptive gradient checkpointing, preview jobs, monitor progress and audition adapters in the Library.
- **Added** — Optional captioning, stem separation, vocal analysis and score extraction workflows. Later updates moved optional installation into Settings.
