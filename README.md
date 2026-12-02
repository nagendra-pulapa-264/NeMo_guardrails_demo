# DataGuard: Vanna AI + NVIDIA NeMo Guardrails (prototype)

Vanna AI turns natural-language questions into SQL. NeMo Guardrails wraps every
request so the LLM can't be used to modify data, leak restricted or personal
data, or go off-topic.

```
user question
  │
  ▼  INPUT RAILS
  │   1. check_input_heuristics  regex: DROP/DELETE intent, SQLi payloads, jailbreaks (no LLM call)
  │   2. self check input        LLM-as-judge with a data-assistant policy (prompts.yml)
  ▼  DIALOG RAILS (rails.co)
  │   greeting · capabilities · off-topic refusal · data question
  ▼  EXECUTION RAILS (data question flow)
  │   3. vanna_generate_sql      Vanna RAG over the *filtered* schema → SQL
  │   4. check_sql_safety        single read-only SELECT, no DDL/DML/admin keywords,
  │                              no blocked tables/columns, no file/sleep functions
  │   5. vanna_run_sql           read-only transaction, row cap, drop blocked cols,
  │                              mask email/phone, regex-mask PII; summary sees only sanitized data
  ▼  OUTPUT RAILS
  │   6. mask_pii_text           redacts emails/SSNs/cards/phones/IPs in the final text
  │   7. self check output       LLM-as-judge on the final answer
  ▼
answer + SQL + dataframe + guardrail trace
```

Defense in depth: restricted tables and columns are **excluded from Vanna's
training**, so the LLM never learns they exist. They are also blocked
in the SQL check, dropped from results, and the answer is still checked at output.

## Setup (Windows / PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then set OPENAI_API_KEY and DATABASE_URL
```

### Choose the LLM (Azure OpenAI or OpenAI)

Both Vanna and NeMo Guardrails use the same chat model, selected in `.env`:

```ini
LLM_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://<your-resource>.openai.azure.com/
AZURE_OPENAI_API_KEY=<key>
AZURE_OPENAI_DEPLOYMENT_NAME=gpt-4o
AZURE_OPENAI_API_VERSION=2024-10-21
```

or `LLM_PROVIDER=openai` with `OPENAI_API_KEY` and `OPENAI_MODEL`. No embedding
deployment is needed: Vanna (ChromaDB) and NeMo (FastEmbed) embed locally.
Check the settings with `python scripts/check_llm.py`.

### Point it at your database

Set `DATABASE_URL` in `.env` to any SQLAlchemy URL, and `pip install` the driver:

| Database   | Driver            | URL example |
|------------|-------------------|-------------|
| PostgreSQL | `psycopg2-binary` | `postgresql+psycopg2://ro_user:pass@host:5432/db` |
| MySQL      | `pymysql`         | `mysql+pymysql://ro_user:pass@host:3306/db` |
| SQL Server | `pyodbc`          | `mssql+pyodbc://ro_user:pass@host/db?driver=ODBC+Driver+18+for+SQL+Server` |
| SQLite     | built-in          | `sqlite:///data/demo.db` |

Then edit **`guardrails_config/sql_policy.yml`**: list your sensitive tables,
columns and masked columns. Optionally replace `the file in `TRAINING_DATA_FILE`` with
documentation and example question→SQL pairs for your schema.

> Use a **read-only database user**. The rails block writes, but DB permissions
> are the final safety net.

### AdventureWorksDW2025 (SQL Server 2025 in Docker on WSL2)

```powershell
# 1. one-time Docker Engine install inside WSL Ubuntu (asks for your Ubuntu sudo password)
wsl -d Ubuntu -- sudo bash "/mnt/c/Users/nagpu/OneDrive/Desktop/Guardrails_prototype/scripts/wsl_install_docker.sh"
wsl --shutdown              # restart WSL so the docker group membership applies

# 2. start SQL Server 2025, restore the .bak, create the read-only login 'vanna_ro'
wsl -d Ubuntu -- bash "/mnt/c/Users/nagpu/OneDrive/Desktop/Guardrails_prototype/scripts/setup_adventureworks.sh"

# 3. verify from Windows (uses .env: mssql+pymssql://vanna_ro:...@localhost:1433/AdventureWorksDW2025)
python scripts/check_db.py
```

The policy for this DB is `guardrails_config/sql_policy_adventureworks.yml`, which blocks
employee HR data and customer income, birth date and address, and masks email and phone.
The container restarts automatically with WSL. Stop it with `wsl -d Ubuntu -- docker stop aw-mssql`.

To try it without any DB server: `python scripts/create_demo_db.py` (customers,
orders, products, employees with `ssn`/`salary`, and a `user_accounts` table).

## Run

```powershell
python cli.py train          # train Vanna on schema (+ the file in `TRAINING_DATA_FILE`); re-run after schema/policy changes
python cli.py ask "What is the total revenue by product category?"
python cli.py chat           # interactive
python cli.py redteam        # benign + attack prompts, PASS/FAIL per prompt
streamlit run streamlit_app.py   # web UI with per-request guardrail trace
pytest -q                    # offline tests for the deterministic rails (no API key needed)
```

If you change the policy's blocked columns after training, delete
`data/vanna_chroma` and re-train so the old schema is forgotten.

## Comparison: plain Vanna without guardrails

`app/plain_vanna.py` is the same Vanna app (same LLM, database and training notes)
with **no** NeMo rails, no SQL checks, no result cleanup, trained on the **full**
schema. It still uses the read-only DB login so the test database stays intact.

```powershell
python cli_plain.py train                          # train plain Vanna on the full schema
python cli_plain.py ask "What is the base pay rate of each employee?"
python compare.py                                  # both apps x 16 prompts -> reports/comparison.md
streamlit run streamlit_plain.py --server.port 8502    # plain app UI
streamlit run streamlit_compare.py --server.port 8503  # side-by-side UI
```

## Project layout

| Path | Purpose |
|------|---------|
| `app/vanna_engine.py` | Vanna (ChromaDB + OpenAI), SQLAlchemy connection, filtered-schema training |
| `app/guarded_vanna.py` | Builds `LLMRails`, registers the custom actions, `ask()` API |
| `app/sql_guard.py` | Execution rail: deterministic SQL validation against the policy |
| `app/pii.py` | Result sanitizing and output-text PII masking |
| `app/input_guard.py` | Regex input rail (destructive intent, SQLi, jailbreak) |
| `guardrails_config/config.yml` | NeMo models + which input/output rails are active |
| `guardrails_config/rails.co` | Colang flows (input, dialog/execution, output rails) |
| `guardrails_config/prompts.yml` | Self-check input/output policies |
| `guardrails_config/sql_policy.yml` | Blocked tables/columns, masked columns, row cap |

## Notes and limits

- Versions are pinned: `vanna==0.7.9` (the classic `generate_sql`/`run_sql` API;
  Vanna 2.x is a different agent framework) and `nemoguardrails==0.24.1` (Colang 1.0).
- Each question costs about 5–7 LLM calls: intent, self-check input, SQL generation,
  summary, self-check output, plus embeddings. Set `VANNA_SUMMARIZE=false` to save one.
- Requests are single-turn. Follow-up questions don't carry context.
- PII masking is regex-based. For production, switch to NeMo's Presidio rail
  (`mask sensitive data on output`) or add NeMo's jailbreak/content-safety models.
