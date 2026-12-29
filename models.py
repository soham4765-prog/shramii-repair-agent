"""Local, checksum-verified models. No remote inference or phone calls."""
import hashlib
import os
from pathlib import Path
from functools import lru_cache
from urllib.request import urlopen
import shutil
import tempfile
from threading import Lock
from langchain_core.language_models.llms import LLM

CACHE = Path(os.getenv('REPAIR_MODELS', Path.home()/'.cache'/'shramii'))
QWEN = 'Qwen2.5-1.5B-Instruct-Q4_K_M.gguf'
MINI = 'Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/main/'
FILES = {
    QWEN: ('bartowski/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/'+QWEN,
           '1adf0b11065d8ad2e8123ea110d1ec956dab4ab038eab665614adba04b6c3370'),
    'model_quantized.onnx': (MINI+'onnx/model_quantized.onnx',
           '66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc'),
    'tokenizer.json': (MINI+'tokenizer.json',
           'b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441')
}

def checksum(file):
    with file.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

@lru_cache
def asset(name):
    CACHE.mkdir(parents=True,exist_ok=True)
    path=CACHE/name
    url,expected=FILES[name]
    if path.exists() and checksum(path)==expected:
        return str(path)
    print('Fetching',name,flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        partial=Path(tmp)/name
        with urlopen('https://huggingface.co/'+url,timeout=180) as response, partial.open('wb') as out:
            shutil.copyfileobj(response,out,1024**2)
        if checksum(partial)!=expected:
            raise ValueError('Unexpected checksum for '+name)
        partial.replace(path)
    return str(path)

@lru_cache
def engine():
    from llama_cpp import Llama
    return Llama(model_path=asset(QWEN),n_ctx=2048,n_threads=min(2,os.cpu_count() or 1),
                 n_batch=256,chat_format='chatml',verbose=False,seed=42)

lock=Lock()

class LocalQwen(LLM):
    """LangChain adapter. Constrained JSON for extraction and grounded answers."""
    schema_json_text: str | None=None

    @property
    def _llm_type(self):
        return 'qwen2.5-1.5b-instruct-gguf'

    def _call(self,prompt,stop=None,run_manager=None,**kwargs):
        from llama_cpp import LlamaGrammar
        grammar=LlamaGrammar.from_json_schema(self.schema_json_text,verbose=False) if self.schema_json_text else None
        with lock:
            result=engine().create_chat_completion(messages=[{'role':'user','content':prompt}],
                temperature=0,seed=42,max_tokens=160,grammar=grammar,stop=stop)
        return result['choices'][0]['message']['content'].strip()

if __name__=='__main__':
    for name in FILES:
        print(asset(name))
