# Shramii | Repair visit confirmation

Soham Bhoir · AI/ML internship assignment · Mock data only

A repair service has ten visits scheduled for tomorrow, three technicians and four customers ready to take a freed slot. The LangGraph workflow simulates a phone menu, extracts appointment details and creates a dispatch list. No real phone numbers or outbound calls are used.

[Open in Colab](https://colab.research.google.com/drive/1UmsV3Q7TLvW3PigoiXnkn-fVoPzYg2dp) · [Three-minute demo](Shramii_Demo.mp4) · [Agent flow](Flow.pdf) · [Integration design](Integration.pdf) · [Saved results](results.zip)

## Public LangSmith traces

- [Successful Hindi confirmation](https://smith.langchain.com/public/033afd35-37c9-4093-90d3-da39dfdf9b05/r/01a2c026-8f9d-794f-8b45-fc33fedb95b5) — Qwen extracts details and the decision agent confirms the visit.
- [Failed cancellation](https://smith.langchain.com/public/54b81674-a0d2-4574-b4ff-51ad6d5e87b9/r/01a2c027-7170-7554-b1b8-13e770b36b33) — PostgreSQL rejects the decision agent’s row lock during a controlled read-only transaction. The retry is outside the failed trace.

The second run exercises the full calling and decision path with a valid key 2. The database refuses SELECT FOR UPDATE in the decision node. The transaction rolls back. The test checks that the original visit is still pending, no response was committed and no MongoDB document was saved. It retries the same event ID once with write access restored. Only Diya moves off the waiting list. Compare results/hosted/failure.json and results/hosted/recovery.json in the results archive. This is controlled fault injection scoped to a disposable transaction.

## Quick start

**Colab** — Open the notebook above on a fresh Linux x86-64 CPU runtime. Run all cells. The notebook recreates the source files, installs packages, starts PostgreSQL and MongoDB on loopback and runs the full suite. The model files total about 1.1 GB on first download. Allow several minutes for the tests. Subsequent calls reuse the loaded models. Start a new VM before running the database bootstrap from scratch.

**Local** — Use Python 3.12, Docker Compose v2 and a CPU with sufficient memory for both models. Linux x86-64 is the reference environment. Run these commands from the project directory.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python models.py
docker compose up -d --wait
export DATABASE_URL=postgresql://postgres:mock_only@127.0.0.1:55432/postgres
export MONGO_URI=mongodb://127.0.0.1:57017
python -m pytest -q
python demo.py
python cli.py
```

Use dedicated, disposable databases. Each Store creates its own repair_<random> PostgreSQL schema and matching MongoDB database. The demo prints the namespace. Stop the local services with `docker compose down`. The credentials in compose.yaml are for a loopback demo only. Extract results.zip to inspect recorded examples without running the project.

## How the agents work

1. **Calling** checks the opt-out flag first. A missed attempt and a wrong key are held for retry. Key 2 cancels, while 1 and 3 request a problem, landmark and preferred time. The simulator handles one input event at a time. It never dials a phone.
2. **Detail** runs a LangChain prompt through a local [Qwen2.5 1.5B Instruct model](https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF) in llama.cpp. A JSON grammar and Pydantic enforce the output structure. The validator checks literal source spans, restores complete clauses where possible, and accepts exactly one supported time window. Explicit hazards, opt-outs, absences, vague dates and questions are routed first by deterministic checks. The model can still miss unusual wording. Incomplete details stay on hold.
3. **FAQ retrieval** reads the [FAQ](faq.md) and [prices](prices.md). Each Markdown section contains a topic, alternate questions and two approved answers. The [multilingual MiniLM encoder](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2) runs locally through ONNX Runtime. We mean-pool token embeddings with the attention mask and normalize the vectors. FAISS searches by inner product, equivalent to cosine similarity after normalization. Scores below 0.65 and explicitly unsupported requests go to a person. The cutoff is a demo choice, not a calibrated probability. A high score can still retrieve an incorrect topic.
4. **Grounded response** supplies the retrieved passage to Qwen. Constrained decoding permits only the documented answer or UNKNOWN. The agent checks the output against the passage, records the document, topic and score, and cites the source. This deliberately limits paraphrasing of prices. Devanagari queries receive Hindi evidence, while English and Romanized Hindi use English evidence. Edit the Markdown files and restart the process to rebuild the index.
5. **Decision** serializes allocation by service day in India. A full window leaves the original seat on hold. Cancellations, explicit absences and successful time changes release the old seat to the first compatible pre-approved waiting customer. The final view includes only confirmed or replacement visits.
6. **Handoff** records an urgent, coordinator or no-contact queue in MongoDB. A live operator notification service is outside the simulation. A repeated event ID avoids a second allocation. PostgreSQL commits before the MongoDB upsert. Integration.pdf describes an outbox to reconcile this gap in production.

## Try these inputs

| Key | Reply | Expected behaviour |
|---|---|---|
| 3 | Mera cooler bahut awaaz karta hai, school ke paas, shaam ko aana | Capture noise complaint, school and 16–18 |
| 1 | सुबह आना, बस स्टॉप के सामने, कूलर पानी छोड़ रहा है | Capture the bus stop and 09–11 |
| 1 | Can I settle the bill in cash? | Cite faq.md#payment |
| 1 | जांच का शुल्क कितना है | Cite prices.md#inspection and ₹249 |
| 1 | How much will the repair cost? | Escalate without treating inspection as the total |

A supported FAQ answer asks again for the remaining details. A subsequent response needs a new input event. Hindi and Hinglish coverage is strongest when the three fields are separated by commas. The ten training.jsonl examples are demonstrations only. No model was fine-tuned.

## Why two databases?

PostgreSQL enforces foreign keys, transactional reassignment and a partial unique index on (day, technician, slot). Both pending and review rows reserve capacity. final_schedule is a view so dispatch cannot drift from visit status. Select the printed schema with SET search_path TO followed by its name, then execute schedule.sql.

MongoDB keeps variable-length conversation turns, optional extracted fields, source references and decisions together. In mongosh select the matching database using use followed by its name. Run these queries.

```javascript
db.calls.findOne({customer: 6})
db.calls.find({handoff: true}, {_id: 0, customer: 1, queue: 1, reason: 1})
```

## Recorded results

The PDF specifies behaviours and leaves the exact responses open. These are the implemented acceptance criteria. The live database tests in test_project.py check each outcome. The 27 tests passed locally. Full records are in results.zip.

| Case | Input | Observed outcome |
|---|---|---|
| 1 | 7 | Invalid key recorded, repeat choices, hold |
| 2 | No answer | Null key recorded, retry pending |
| 3 | 1 then away | Release, backfill with Kabir, coordinate another date |
| 4 | Maybe after lunch | Human clarification, no guessed window |
| 5 | Full morning | Original slot held, coordinator to offer alternative |
| 6 | Burning smell | Urgent queue, no routine dispatch |
| 7 | Total repair price | No invented price, human quote |
| 8 | Stop calling | Suppress future calls, review without contact |
| 9 | Hindi confirmation | Mira with Cyrus, 09–11 |
| 10 | 2 | Cancel, assign Diya to Arun, 16–18 |

Final dispatch contains three visits including Kabir with Bina at 11–13. Six cases are in the human queue. Tests also verify successful rescheduling, replay protection, model failure, supported questions and a rejected duplicate slot.

## Reproduce the traces

By default the demo saves local SDK exports and makes no hosted inference calls. To send new mock runs to LangSmith, use the Colab Secrets option in section 6 or set LANGSMITH_API_KEY in the process environment, enable LANGSMITH_TRACING=true and run `python -c "from demo import traces; traces()"`. The target is the shramiicallingagent agent in its local environment. Change the agent address in demo.py if using another workspace. New runs stay private unless shared separately. Never commit a real credential.

## Review guide

Spend three minutes on the menu and customers, four on routing and multilingual extraction, three on retrieval and abstention, four on transaction safety, three on the failure and retry, and three on integration. Explain why an inspection quote cannot answer a repair-total question and why an unresolved visit reserves capacity without dispatching a technician.

The narrated video replays recorded outputs. Local verification used real PostgreSQL 16.2 and MongoDB 7.0.14 with Python 3.12. The Docker Compose file is provided for convenience and was not used to start those local tests.
