# Adapted for Flash LoRA Studio from Lucere AFV1 Trainer 5c7dc1c. See ../NOTICE.
"""Where things live. Everything the program writes stays inside its own folder."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data'
RUNS = DATA / 'runs'
TOKEN_CACHE = DATA / 'cache' / 'tokens'
LATENT_CACHE = DATA / 'cache' / 'latents'
SETTINGS = DATA / 'settings.json'
VENDOR = ROOT / 'vendor'
FRONTEND = ROOT / 'frontend' / 'dist'

# The audio tokenizers. Flash's own was not released; these community ones give tokens Flash's renderer treats
# almost like its own. Revisions are pinned so that what is downloaded is what was reviewed.
# The first two are MERT features and a quantizer on the same 32,768-entry codebook, and run on the same inference
# code, taken from the WannabeTokenizer repository. The third (engine 'lm') is Flash's own language model with a
# LoRA and a small projector: it reads the audio encoder's latent of a song and writes the tokens (lm_tokenizer.py).
# It has no code of its own to download, but needs the audio encoder below.
#   shift: frames the output is moved forward to land on Flash's clock (flash[i] == tokenizer[i + shift]), as measured.
CODE_REPO = 'ManyOtherFunctions/Yue2-WannabeTokenizer'
CODE_REVISION = '093dc3d008601abc2c3ae51eceebf61329805a40'
CODE_DIR = VENDOR / 'WannabeTokenizer'
TOKENIZERS = {
    'flash-audiotok-v1': dict(
        label='Flash Audio Tokenizer v1', repo='HoppouAI/ACE-Music-v1-Flash-Audio-Tokenizer',
        revision='d189e3634208cdcb0cee6cdfbb458543e5130f43', folder=VENDOR / 'FlashAudioTokenizer',
        weights='flash-audiotok-v1.safetensors', extra=['LICENSE', 'NOTICE', 'README.md'], shift=0, bytes=1_698_037_984),
    'wannabe-v3': dict(
        label='WannabeTokenizer V3', repo=CODE_REPO, revision=CODE_REVISION, folder=CODE_DIR,
        weights='WannabeTokenizerV3.safetensors', extra=[], shift=1, bytes=1_700_000_000),
    'flash-audiotok-lm': dict(
        label='Flash LM Audio Tokenizer', repo='HoppouAI/ACE-Music-v1-Flash-LM-Audio-Tokenizer',
        revision='4bf3f89aedf20ee4bda487e56814e7dfa730dc02', folder=VENDOR / 'FlashLMAudioTokenizer', engine='lm',
        weights='flash-audiotok-lm-lora.safetensors', projector='flash-audiotok-lm-projector.safetensors',
        extra=['LICENSE', 'NOTICE', 'README.md'], shift=0, bytes=284_751_136),
}
# The audio encoder: it turns a recording into the 128-channel latent the DiT paints (Flash's own encoder was not
# released either). Needed to train the DiT, and by the 'lm' tokenizer, which reads that latent.
# One model file and one Python file, Apache-2.0.
ENCODER = dict(
    label='AceSpecEncoder V2', repo='romananderson/ACE-Music-V1-Flash-utils', revision='489cf0671de7b5d0bf0d070ae833e470e87baee7',
    folder=VENDOR / 'AceSpecEncoder', code='ace_spec_encoder_v2.py', weights='ace_spec_encoder_v2.safetensors',
    extra=['README.md'], bytes=168_874_368)
# The captioner: it listens to a song and writes its caption, for the songs that have none (captioner.py).
# ACE-Step Captioner by the ACE-Step team (MIT), in the GGUF conversion by dernet, run by llama.cpp b10796 with the
# audio library ("mtmd") built from the three patches of koda-dernet/acestep-captioner: without them llama.cpp
# hears silence that is not in the song. The library is built by us and published in this repository's releases;
# the release holds the patches and says how it was built. Every file comes from a fixed address and is used only
# if its SHA-256 is the one written here. Windows with an NVIDIA card only: no other build has been tried.
#   kind: model = kept as it is; archive = unpacked into the engine folder, then deleted;
#         overlay = copied over the file of the same name in the engine folder.
_GGUF = 'https://huggingface.co/dernet/acestep-captioner-GGUF/resolve/732354f20c9dd5fa1c037d0e301e8bf837c1cf8e/'
_LLAMA = 'https://github.com/ggml-org/llama.cpp/releases/download/b10796/'
_MTMD = 'https://github.com/Estylon/Lucere-AFV1-Trainer/releases/download/captioner-engine-b10796-1/'
CAPTIONER = dict(
    label='ACE-Step Captioner', repo='dernet/acestep-captioner-GGUF', engine_repo='koda-dernet/acestep-captioner',
    folder=VENDOR / 'captioner', model='acestep-captioner-Q4_K_M.gguf', projector='acestep-captioner-mmproj-Q8_0.gguf',
    files=[
        dict(kind='model', name='acestep-captioner-Q4_K_M.gguf', url=_GGUF + 'acestep-captioner-Q4_K_M.gguf', bytes=4_683_072_224,
             sha256='1c6fb97c2599dc259af70bbfc89a65da24360ba55d7b982366ca32f7e2ae8786'),
        dict(kind='model', name='acestep-captioner-mmproj-Q8_0.gguf', url=_GGUF + 'acestep-captioner-mmproj-Q8_0.gguf', bytes=1_546_983_040,
             sha256='77f15ee6e123a85deb2e853ef08d791613e2350c3cd24e033e99e6bad027a8b8'),
        dict(kind='model', name='LICENSE', url=_GGUF + 'LICENSE', bytes=1087,
             sha256='c715522cdd716fdf2f8e72b238bde20398a1d66e1606cb545bb45ec6ddb42dd7'),
        dict(kind='model', name='NOTICE', url=_GGUF + 'NOTICE', bytes=1444,
             sha256='fa28108bede353faaf439c879b5b562205e515344ee1ad5a7ef64c68e021e62c'),
        dict(kind='archive', name='llama-b10796-bin-win-cuda-13.3-x64.zip', url=_LLAMA + 'llama-b10796-bin-win-cuda-13.3-x64.zip',
             bytes=149_559_405, sha256='433b6d15595e1bad8bba550461f9765e8bb1c33d2d53977dd0e33a29138c1dbf'),
        dict(kind='archive', name='cudart-llama-bin-win-cuda-13.3-x64.zip', url=_LLAMA + 'cudart-llama-bin-win-cuda-13.3-x64.zip',
             bytes=390_970_417, sha256='1462a050eb4c684921ba51dcc4cc488a036674c3e73e9945ee705b854808d03e'),
        dict(kind='overlay', name='mtmd.dll', url=_MTMD + 'mtmd.dll', bytes=2_406_400,
             sha256='eccebed36057f0f7fe265793a3c7ad0677245c4465c5ca4ad45855e645c26082'),
        dict(kind='overlay', name='LICENSE.llama.cpp', url=_MTMD + 'LICENSE.llama.cpp', bytes=1078,
             sha256='94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d'),
        dict(kind='overlay', name='LICENSE.acestep-captioner-patches', url=_MTMD + 'LICENSE.acestep-captioner-patches',
             bytes=1108, sha256='297a169347dcb836c4aa0953e191eabe60733ab986dfe099f2291208069732a0'),
    ])
# The transcriber: the captioner's twin, it writes the lyrics of a song (captioner.py). ACE-Step Transcriber by the
# ACE-Step team (MIT), converted by us to the same compact form as the captioner with llama.cpp b10796's own
# converter and quantizer (convert_transcriber.py), published by us on Hugging Face and run by the same engine.
_TRANSCRIBER = 'https://huggingface.co/Esty/acestep-transcriber-GGUF/resolve/2b5cb9779743da78a8bc703d6b4201b4181a6a49/'
TRANSCRIBER = dict(
    label='ACE-Step Transcriber', repo='ACE-Music/acestep-transcriber', gguf_repo='Esty/acestep-transcriber-GGUF',
    model='acestep-transcriber-Q4_K_M.gguf', projector='acestep-transcriber-mmproj-Q8_0.gguf',
    files=[
        dict(kind='model', name='acestep-transcriber-Q4_K_M.gguf', url=_TRANSCRIBER + 'acestep-transcriber-Q4_K_M.gguf', bytes=4_683_072_192,
             sha256='edec8f54319459ffc89d95968e9d3f11dffd29d0ad90d30d4cf32a661acc017a'),
        dict(kind='model', name='acestep-transcriber-mmproj-Q8_0.gguf', url=_TRANSCRIBER + 'acestep-transcriber-mmproj-Q8_0.gguf', bytes=1_549_993_600,
             sha256='e6e239620d7be6016dd2d0c1c16b052fb1aa64d230990215f81749b3b3ad6b2f'),
    ])
# The score writer: it listens to a song and writes its score, for the songs that have none (scores.py).
# SheetSage2-Refined by anime-song, a fine-tune of SheetSage2 (m-a-p) on MERT-v2-FullSong (m-a-p). The code is MIT; the
# weights are CC BY-NC 4.0, for non-commercial use only: that is why it is never downloaded without being asked. Only
# the files this program uses are fetched, from fixed revisions, and each only if its SHA-256 is the one written here.
_SCORER = VENDOR / 'SheetSage2Refined'
_SCORER_URL = dict(
    code='https://raw.githubusercontent.com/anime-song/SheetSage2-Refined/edb9e7562be134aac92d1eadf5bfe868453d9386/',
    model='https://huggingface.co/anime-song/SheetSage2-Refined/resolve/5e9c494941b8c0bb322d9f17f365a6f886d5e562/')


def _scorer(part, name, size, sha256):
    return dict(kind=part, name=f'{part}/{name}', url=_SCORER_URL[part] + name, place=_SCORER / part / name, bytes=size, sha256=sha256)


SCORER = dict(
    label='SheetSage2-Refined', repo='anime-song/SheetSage2-Refined', folder=_SCORER,
    files=[
        _scorer('code', 'LICENSE', 1_251, '7445fab664dca9b137be6c972bbd22ec4a1723084eea96192c3b15dacc3aecd7'),
        _scorer('code', 'sheetsage2_refined/__init__.py', 551, '0e1638e0a4620a08a3ee5d47decfbec977885496b36fb76c00622552544ec7d7'),
        _scorer('code', 'sheetsage2_refined/decoder.py', 6_204, '0aa680f32000340a58be3f5954d31ece9990bde6f34822bf2362e4074aa08b8a'),
        _scorer('code', 'sheetsage2_refined/encoder.py', 9_675, '48b225b5b610b2b9a47236a761610401c02b99e587bae16005bc1f13a87efc41'),
        _scorer('code', 'sheetsage2_refined/engine.py', 20_007, '78f1ea13a82e2cb5b9c5d99724df59ce70c9bcf556948e99df8fd7c8761ce846'),
        _scorer('code', 'sheetsage2_refined/grammar.py', 8_376, '81fa0a36353bba31fdd47fca6ec4464545113ddaf71d88ac7024c9ba48c5253a'),
        _scorer('code', 'sheetsage2_refined/heads.py', 15_843, '58e1fc6b67cc3ecf0893a08087bba1352ac207398d23ec3c9f4f176ac8cc5b9c'),
        _scorer('code', 'sheetsage2_refined/model.py', 3_482, 'e62c9e6caa61c28e8f130f80ae7aa4652b7cfc780f2bcb26179caba20d18f5d3'),
        _scorer('code', 'sheetsage2_refined/pipeline.py', 8_299, 'a23977c3f68c440356345091afed4c35b1682d76e2eef1073e01087216dec912'),
        _scorer('code', 'sheetsage2_refined/theory.py', 5_116, '1bceec204d5fa4bfe515181baf83221f22d8d0109556cb44d881ffd42ffb0999'),
        _scorer('code', 'sheetsage2_refined/transcribe.py', 20_523, '979261a93d0c6e625bf1c8adecf2a5fe896958d11c157c62d0a196f75427fbc1'),
        _scorer('code', 'sheetsage2_refined/vocab.py', 13_511, '158d1f3bfb62f6db1afa1b0f7ed5b831ac470bf256c502ee58a6b97501c64151'),
        _scorer('model', 'config.json', 2_260, '4673b3055583e03d400a62247bddf31d550ebfc6816da548b7269d95cf12a082'),
        _scorer('model', 'decoder.safetensors', 178_121_648, 'ac7c563bc84e59c5a4fdeae45767464085e1fd46ed5b1ba78fc333c32953594a'),
        _scorer('model', 'bar_features.safetensors', 90_280, '4a6fc26842fc72a69c70aee7d382ef05a820213df4081b757052ba13529d0fa0'),
        _scorer('model', 'heads/bar-v5-f0.safetensors', 7_965_112, '6da8544dc568c11af985ff60e2f5f323de69a858706fa2ba2592464d316376d8'),
        _scorer('model', 'heads/bar-v5-f1.safetensors', 7_965_112, '680b50a92897e61a1e0e18d683e47977c0041120147d73dfa10865f4fe2f8bd0'),
        _scorer('model', 'heads/chord-detail-c3.safetensors', 34_995_676, '301048eaedcafa65d871cc822dedbaa29efddd9d7fae59c35349b0b91934c60a'),
        _scorer('model', 'heads/chord-v1.safetensors', 7_858_404, 'a7a7003789b7f8e56bde74018f511fd1701565190536ef9a40bcac59458ed5a1'),
        _scorer('model', 'heads/multi-v2.safetensors', 7_901_828, 'c454334bcb6d9d338e0f19c007224e01c645e298ed6dae995f86ac0390de1d8a'),
        _scorer('model', 'sheetsage2/model.safetensors', 2_708_194_940, '68ea331558421117c5cdffe7f26c80ed1296fca3780508b7262810915e90ff26'),
        _scorer('model', 'sheetsage2/LICENSE', 20_000, '73593d6cad4ca80f3ab1448a4908f92ab802dfffe029561e3b12fa7d07c8b87c'),
        _scorer('model', 'sheetsage2/NOTICE.md', 985, 'b951eb5571ee514d94ccab2f1b8e8c6e65e0879348c3ba5d15b9a1871af1d3f2'),
        _scorer('model', 'LICENSE', 20_193, '951fa8b7033ceec8af0352029ef551c61ae5f80d515cb6577fcd84975a1197ec'),
    ])
DEFAULT_TOKENIZER = 'flash-audiotok-v1'
OLD_RUNS_TOKENIZER = 'wannabe-v3'      # trainings made before there was a choice


def tokenizer_weights(kind):
    spec = TOKENIZERS[kind]
    return spec['folder'] / spec['weights']


def tokenizer_ready(kind):
    spec = TOKENIZERS[kind]
    if not tokenizer_weights(kind).is_file() or list(spec['folder'].glob('.cache/huggingface/download/*.incomplete')):
        return False
    if spec.get('engine') == 'lm':
        return (spec['folder'] / spec['projector']).is_file() and encoder_ready()
    return (CODE_DIR / 'wannabe_tokenizer' / 'quantizer.py').is_file()


def encoder_ready():
    folder = ENCODER['folder']
    return (folder / ENCODER['weights']).is_file() and (folder / ENCODER['code']).is_file() \
        and not list(folder.glob('.cache/huggingface/download/*.incomplete'))


def selected_tokenizer():
    """The tokenizer new trainings use: the one chosen in Setup, else one that is installed, else the suggested one."""
    chosen = load_settings().get('tokenizer')
    if chosen in TOKENIZERS:
        return chosen
    return next((kind for kind in TOKENIZERS if tokenizer_ready(kind)), DEFAULT_TOKENIZER)


def load_settings():
    try:
        return json.loads(SETTINGS.read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_settings(values):
    current = load_settings()
    current.update(values)
    DATA.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(current, indent=1, ensure_ascii=False), encoding='utf-8')
    return current
