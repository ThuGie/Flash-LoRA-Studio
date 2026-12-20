# Studio tools

## Prepare the dataset

Scan recordings in Tools → Dataset audit. The scan reads audio in blocks, checks duplicate hashes, counts near-peak frames, checks quiet edges and flags dense lyrics. Text and existing Analyzer results suggest language and vocal groups. Speaker clusters have no fixed gender. Confirm uncertain labels, enter alternate descriptions one per line and save each track. Group labels affect sampling only. The original lyrics and language fields remain unchanged.

Optional trimming creates run-specific audio copies when there is enough quiet material to remove. It leaves about 350 ms of padding and skips aligned clips. Balancing repeats smaller groups to match the largest. Unknown is a separate group. This can substantially increase training time, especially with rare languages. Caption rotation uses alternate descriptions during LM training. Tokenization uses the primary description. DiT uses its cached conditioning.

## Compare runs

Training → Training experiments offers AdamW or Adam and attention, MLP or all supported LM projections. The three-trial search uses one tokenizer, a held-out split and up to three epochs. It compares the selected rate and rank, half rate, and an alternate rank with alpha equal to rank. It skips listening samples and refit. Compare completed trials by held-out music loss in Tools → Reports. Use listening tests before choosing a longer training run.

Set validation patience to zero to disable early stopping. To compare audible checkpoints, enable LM listening samples with a fixed seed, prompt, lyrics and interval. Reports include new sample duration, peak, RMS and quiet fraction. They do not measure singer identity. DiT validation uses held-out flow loss. Compare like targets and datasets.

R_song is draws divided by prepared tracks or clips. R_sec is heard seconds divided by total prepared duration. R_cap uses distinct configured captions, so stochastic shortening can change actual reuse. D uses peak learning rate times steps times alpha/rank. Scheduled D sums the recorded learning rates instead. Neither measures actual parameter displacement. Reports separate the validation training phase from all-data refit. Older runs without per-update telemetry show approximate planned maxima.

Tokenizer comparison measures frozen LM music-token loss on up to three training songs. It measures token predictability, not waveform accuracy. Training benchmarks compare checkpointing strategies. Generation benchmarks create real 15-second songs with Flash and optionally LvW. Times include loading. The hardware wizard checks native precision support without changing renderer precision.

## Manage Studio

- **Adapters** checks local tensor headers. Mix two compatible native LM adapters with matching modules into a separate file in output/mixes. Combined rank is limited to 256. Header checks cannot guarantee successful generation.
- **Queue** schedules the first waiting job in local time. Reorder to run another job first. Duplicating training creates a new run from the current dataset. Retrying uses the existing run. LM can use a saved resume state. DiT may restart. A failed generation can retry once when no WAV exists. An interrupted worker puts the queue on hold.
- **Overnight settings** check disk reserve between jobs. Shutdown requires explicit selection and a nonempty queue. A successful finish starts a two-minute countdown. Save settings with shutdown unchecked to cancel. A server restart disarms shutdown.
- **Storage** shows logical file sizes. Shared links and caches can make these differ from actual free space. Removals are permanent and require an idle queue and typed confirmation. Deleting resume state prevents continuation.
- **Updates** compares supported pins and discovers Hugging Face releases by tag. Studio checks King Balance, King Diverse, LvW, Luni, MS2 and Hissyfilter when the page opens and every six hours while open. In-app notices are enabled by default. Enable desktop notifications for browser alerts. Dismissing a revision leaves future alerts enabled. A repository change can be documentation or an optional feature that the local renderer does not use.

  Install tested versions in Settings first. When the expected weight files change, use **Update weights** with the queue empty. The worker rechecks the revision, downloads changed safetensors, verifies hashes, tensor names, shapes and data types, and keeps the original installation for **Restore tested version**. A matching layout cannot guarantee audio quality. The updater does not import new community Python code or change the base Flash model, tokenizers or locally trained LoRAs. Remove inactive copies under Storage.

   Official HTTPS Git clones can check for updates, fast-forward and return to the previously saved commit. Restart Studio after updating and run Setup if dependencies changed. Rollback affects tracked files only.
- **Library** plays filtered search results as a list and keeps playback active while navigating. Playlists, ratings and favorites are local to the installation. New batch generations, reused settings and retakes retain version links.
