# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""How the transcriber's two files were made. The program never runs this: it is here so the files can be made again.

The ACE-Step Transcriber (ACE-Step/acestep-transcriber on Hugging Face, MIT, about 22 GB) is converted with the
converter of llama.cpp b10796, which knows the Qwen2.5-Omni architecture under one class name only and looks for a
SentencePiece vocabulary this model does not have. This wrapper gives it the name it knows and the vocabulary the
model does have, and changes nothing else.

  python convert_transcriber.py <llama.cpp source folder> <model folder> --mmproj --outtype q8_0 \\
         --outfile acestep-transcriber-mmproj-Q8_0.gguf
  python convert_transcriber.py <llama.cpp source folder> <model folder> --outtype f16 \\
         --outfile acestep-transcriber-f16.gguf
  llama-quantize acestep-transcriber-f16.gguf acestep-transcriber-Q4_K_M.gguf Q4_K_M

The Python that runs it needs torch, transformers and numpy (the trainer's own environment has them); llama-quantize
is in the captioner's engine folder. The f16 file (15 GB) is only a step and can be deleted afterwards.
"""
import sys

if __name__ == '__main__':
    source = sys.argv[1]
    sys.path.insert(0, source)
    import convert_hf_to_gguf as converter
    from conversion import qwenvl

    original = converter.get_model_architecture
    ALIAS = {'Qwen2_5OmniForConditionalGeneration': 'Qwen2_5OmniModel'}
    converter.get_model_architecture = lambda hparams, kind: ALIAS.get(original(hparams, kind), original(hparams, kind))
    qwenvl.Qwen2VLModel.set_vocab = lambda self: self._set_vocab_gpt2()
    sys.argv = ['convert_hf_to_gguf.py'] + sys.argv[2:]
    converter.main()
