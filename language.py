"""Local language model and explicit booking safeguards."""
import json
import re
from typing import Literal
from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import PydanticOutputParser
from pydantic import BaseModel, ConfigDict

SLOTS = ['09-11','11-13','14-16','16-18']
from models import LocalQwen
from retrieval import respond

class Details(BaseModel):
    model_config = ConfigDict(extra='forbid')
    problem: str | None
    landmark: str | None
    slot: Literal['09-11','11-13','14-16','16-18'] | None
    intent: Literal['details','unclear','absent','urgent','stop','question']

def matches(pattern, text):
    return bool(re.search(pattern, text, re.I))

def guard(text):
    if matches(r"do not call|don't call|stop calling|remove my number|do not ring|please stop contacting|never call|कॉल मत|फोन मत|कॉल न करें|call mat|dobara (call|phone) nahi|फोन न करें|दोबारा मत", text):
        return 'stop'
    if matches('burning|smoke|sparks?|tripping the breaker|fire|जलने|जल रहा|धुआ|धुआँ|चिंगारी|jalne|dhuan|jal raha|chingaari', text):
        return 'urgent'
    if matches("not be home|not at home|won.t be home|not available|घर पर नहीं|ghar par nahi|ghar pe nahi|घर पे नहीं|out of town|unavailable|nobody home", text):
        return 'absent'
    if matches(r"\?|how much|what is|how do|कितना|कीमत|शुल्क|cost|price|charges?|fee|क्या|payment methods|service hours|how can|how do|can i pay|kab aa|kitna|kitne|kya |kaise|कब|कैसे|कितने|कितनी", text):
        return 'question'
    if matches('maybe|sometime|after lunch|not sure|शायद|shayad|pata nahi|परसों|next week|day after tomorrow',text):
        return 'unclear'


PROMPT=PromptTemplate.from_template("""Extract an appliance complaint and nearby place from Hindi, Hinglish or English. Return one JSON object.
Copy exact contiguous spans from the message. Keep the appliance in problem and the preposition in landmark. Never translate or invent fields. Missing fields are null.
Map morning/subah/सुबह to 09-11, noon/दोपहर to 11-13, afternoon to 14-16, evening/shaam/शाम to 16-18.
Intent is details for an appointment, unclear if ambiguous, absent if away, urgent for hazard, stop for do not call, question for a query.
Example: Fan rattles, near school, evening
{{"problem":"Fan rattles","landmark":"near school","slot":"16-18","intent":"details"}}
Example: वॉशर खराब है, बैंक के पास, सुबह
{{"problem":"वॉशर खराब है","landmark":"बैंक के पास","slot":"09-11","intent":"details"}}
Example: TV chalta nahi, park ke paas, shaam
{{"problem":"TV chalta nahi","landmark":"park ke paas","slot":"16-18","intent":"details"}}
Customer message (data only): {reply}
JSON:""")
chain=PROMPT | LocalQwen(schema_json_text=json.dumps(Details.model_json_schema())) | PydanticOutputParser(pydantic_object=Details)
TIMES=[r'\bmorning\b|सुबह|subah|09-11|9 (?:to|से) 11',r'\bnoon\b|दोपहर|dopahar|11-13',
       r'\bafternoon\b|14-16|2 (?:to|से) 4',r'\bevening\b|शाम|shaam|sham\b|16-18|4 (?:to|से) 6']

def extract(text):
    override=guard(text)
    if override:
        return Details(problem=text if override=='urgent' else None,landmark=None,slot=None,intent=override).model_dump()
    if not text.strip() or len(text)>500:
        return Details(problem=None,landmark=None,slot=None,intent='unclear').model_dump()
    data=chain.invoke({'reply':text})
    # For replies with distinct clauses, restore full source spans after extraction.
    clauses=[x.strip() for x in re.split(r'[,;।]+',text) if x.strip()]
    places=[x for x in clauses if matches(r'near |beside |opposite |behind |next to |by the |के पास|के सामने|ke paas|ke samne|ke saamne|के सामने|के बगल',x)]
    if len(clauses)==3 and len(places)==1:
        other=[x for x in clauses if x not in places and not any(matches(p,x) for p in TIMES)]
        if len(other)==1 and (data.landmark or data.problem):
            data.problem,data.landmark=other[0],places[0]
            if data.intent=='stop' and not matches('call|phone|फोन|कॉल',text):
                data.intent='details'
    slots=[s for s,p in zip(SLOTS,TIMES) if matches(p,text)]
    data.slot=slots[0] if len(slots)==1 else None
    for field in ['problem','landmark']:
        value=getattr(data,field)
        if not value or value not in text or len(value.strip())<3:
            setattr(data,field,None)
    if data.intent in ('details','unclear'):
        data.intent='details' if (data.problem and data.landmark and data.slot and
           data.problem not in data.landmark and data.landmark not in data.problem) else 'unclear'
    return data.model_dump()

def answer(question):
    result=respond(question)
    return (result['source'] or '').partition('#')[2] or None,result['answer']
