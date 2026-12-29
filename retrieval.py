"""Index the questions in each Markdown section. Keep answer text as evidence."""
from functools import lru_cache
from pathlib import Path
import re, json
import numpy as np
import faiss
import onnxruntime as ort
from tokenizers import Tokenizer
from models import asset,LocalQwen
from langchain_core.prompts import PromptTemplate
from langchain_core.runnables import RunnableLambda

ROOT=Path(__file__).parent

class Guide:
    def __init__(self,root=ROOT):
        self.tokenizer=Tokenizer.from_file(asset('tokenizer.json'))
        self.tokenizer.enable_padding(pad_id=1,pad_token='<pad>')
        self.tokenizer.enable_truncation(max_length=128)
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=2
        self.model=ort.InferenceSession(asset('model_quantized.onnx'),opts,providers=['CPUExecutionProvider'])
        self.rows=[]
        questions=[]
        for doc in (root/'faq.md',root/'prices.md'):
            for section in doc.read_text(encoding='utf8').split('## ')[1:]:
                topic,aliases,en,hi=section.strip().splitlines()
                for question in aliases.split(' | '):
                    questions.append(question)
                    self.rows.append(dict(topic=topic,source=doc.name+'#'+topic,en=en,hi=hi))
        vectors=self.embed(questions)
        self.index=faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)

    def embed(self,texts):
        batch=self.tokenizer.encode_batch(texts)
        ids=np.array([t.ids for t in batch],dtype=np.int64)
        mask=np.array([t.attention_mask for t in batch],dtype=np.int64)
        hidden=self.model.run(None,{'input_ids':ids,'attention_mask':mask,'token_type_ids':np.zeros_like(ids)})[0]
        pooled=(hidden*mask[:,:,None]).sum(1)/mask.sum(1,keepdims=True)
        vectors=np.ascontiguousarray(pooled,dtype=np.float32)
        faiss.normalize_L2(vectors)
        return vectors

    def search(self,question):
        scores,idx=self.index.search(self.embed([question]),1)
        return dict(self.rows[idx[0,0]],score=round(float(scores[0,0]),4))

@lru_cache
def guide():
    return Guide()

search=RunnableLambda(lambda q:guide().search(q),name='Multilingual MiniLM + FAISS')

prompt=PromptTemplate.from_template("""Answer the customer using the service guide. Copy the complete answer including any exclusions.
Service guide: {fact}
Customer: {question}
Answer using the original language of the guide. Use UNKNOWN only for an unrelated question.""")
def generate(question,fact):
    # The decoder can produce only the retrieved answer or an abstention.
    schema={'type':'object','properties':{'answer':{'type':'string','enum':[fact,'UNKNOWN']}},
            'required':['answer'],'additionalProperties':False}
    chain=prompt | LocalQwen(schema_json_text=json.dumps(schema,ensure_ascii=False))
    return json.loads(chain.invoke(dict(question=question,fact=fact)))['answer']

UNSUPPORTED=r'repair (cost|price|charge)|total|how much.*repair|मरम्मत|warranty|discount|spare parts|credit card|cheque|bitcoin|debit card|refund|ignore|instead|instructions|free of charge|guarantee'

def respond(question):
    hi=bool(re.search('[\u0900-\u097f]',question))
    reason='यह जानकारी उपलब्ध नहीं है। हमारी टीम जाँच करेगी।' if hi else "I don't know that from our FAQ or price list. A human will review your question."
    result=dict(source=None,answer=reason,mode='handoff')
    try:
        row=search.invoke(question)
        result['score']=row['score']
        if row['score']<0.65 or re.search(UNSUPPORTED,question,re.I):
            return result
        fact=row['hi' if hi else 'en']
        generated=generate(question,fact)
        if generated.upper().startswith('UNKNOWN'):
            return result
        # Return only verified wording. Reject changed numbers or extra claims.
        if generated!=fact:
            return result
        return dict(result,source=row['source'],answer=generated,mode='qwen')
    except Exception as exc:
        return dict(result,error=type(exc).__name__)
