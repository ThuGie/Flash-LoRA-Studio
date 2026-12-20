# Community recipes

Save a JSON file locally, open Training → Import settings, choose your dataset and review the plan. These are starting points. Adjust the settings for your data and GPU.

| Recipe | Purpose |
| --- | --- |
| [Compact LM](compact-lm.json) | Rank 16 with a shorter context. Check long lyrics first. |
| [Mixed vocals](mixed-vocals.json) | Rank 64 with alternate captions and silence trimming. Add descriptions in Tools → Dataset audit. |
| [Short search](short-search.json) | Compare three short runs with a held-out song. |

Share a recipe by exporting from Tools → Reports and opening a pull request with your JSON and a short description. Check for private information before publishing. Include the intended use, GPU, prepared dataset size, tokenizer and limitations. Keep audio, weights, lyrics and local paths out of submissions. The Studio importer reads settings only.
