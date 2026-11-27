# Verificador Institucional d'Andorra

Motor de verificació de fets i rigor institucional dissenyat específicament per al **Principat d'Andorra**, construït sobre **Qdrant + OpenAI GPT (Structured Outputs) + FastAPI + Next.js**.

Contrasta declaracions públiques, titulars i sessions del Consell General exclusivament contra fonts oficials andorranes indexades (zero cerques genèriques a internet, zero opinions polítiques, 100% traçabilitat documental).

---

## Arquitectura en 4 capes

1. **Capa A — Corpus de veritat oficial (`Qdrant` + Glossari andorrà):**
   - `bopa_lleis`: textos consolidats, lleis qualificades, decrets legislatius, ordinacions comunals i BOPA.
   - `consell_general`: diaris de sessions, intervencions parlamentàries, esmenes i votacions nominals.
   - `estadistica_gov`: sèries oficials (lloguers, IPC, salaris CASS, immigració, població), Pressupost General, AFA i FEDA (amb taules parsejades a Markdown estructurat).
   - `justicia_tc_tsj`: sentències i doctrina del Tribunal Constitucional i del Tribunal Superior de Justícia.
   - **Expansió i reranking terminològic (`config/andorra_glossary.yaml`):** evita confusions dels LLM amb l'ordenament espanyol o català (BOPA vs. BOE, Comú vs. Ajuntament, IGI vs. IVA, Llei qualificada vs. Ley Orgánica, CASS vs. INSS).
2. **Capa B — Extracció d'afirmacions i classificació temàtica:**
   - Divideix declaracions o transcripcions de plens en afirmacions atòmiques verificables classificades en *Tipus 1 (Dada quantitativa)*, *Tipus 2 (Normativa/procedimental)* o *Tipus 3 (Hemeroteca parlamentària)*.
3. **Capa C — Contrast adversari en paral·lel ("Defensa vs. Fiscalia"):**
   - **Agent 1 (Contextualitzador / Defensa):** busca la lectura, període o subconjunt sota el qual la frase podria ser parcialment o totalment certa.
   - **Agent 2 (Auditor / Fiscalia):** audita contra l'article vigent exacte, les disposicions derogatòries/transitòries, la sèrie completa o la votació real.
   - **Agent 3 (Àrbitre):** emet un veredicte estructurat (`Cert`, `Cert però fora de context`, `Imprecís`, `Fals` o `No verificable`) amb citacions verificades contra els fragments `EV-*` recuperats.
4. **Capa D — Transparència i Dret Planer:**
   - Tradueix en **3 línies clares i sense tecnicismes** què diu realment la llei o la dada oficial al costat del fragment literal.

---

## Connectar el teu Qdrant existent (BOPA / Dret Planer)

Si ja disposes d'una instància Qdrant amb el corpus andorrà indexat:

1. Copia `.env.example` a `.env` i configura:
   ```env
   OPENAI_API_KEY=sk-...
   QDRANT_MODE=remote
   QDRANT_URL=http://localhost:6333
   QDRANT_API_KEY=...
   # Opcional: sobreescriu els noms de col·lecció existents
   QDRANT_COLLECTION_BOPA=nom_de_la_teva_colleccio_bopa
   ```
2. Ajusta els noms de camps del payload a `config/corpus_mapping.yaml` (el connector també detecta automàticament camps comuns com `text`, `content`, `page_content`, `chunk_text`).
3. Comprova la connexió i els camps detectats des de la CLI o des de la pestanya **Corpus oficial i Qdrant** de la interfície web:
   ```bash
   cd backend
   .venv/bin/python scripts/ingest_cli.py inspect
   ```

---

## Posada en marxa ràpida (MVP Fase 1)

### 1. Backend (FastAPI + Python)

```bash
cp .env.example .env
# Afegeix la teva OPENAI_API_KEY a .env (si la deixes buida, s'executa en Mode Demo determinista ancorat al corpus Qdrant local)

cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Per executar els tests del backend:
```bash
cd backend
.venv/bin/pytest -c pyproject.toml tests -v
```

### 2. Frontend (Next.js — Fitxa Interactiva)

```bash
cd frontend
npm install
npm run dev
```

Obre `http://localhost:3000`. Hi trobaràs:
- **Verificar declaració:** contrast individual amb exemples andorrans precarregats.
- **Sessió Consell General:** anàlisi de transcripcions parlamentàries completes amb barra de resum quantitatiu i fitxes interactives.
- **Corpus oficial i Qdrant:** inspector en viu de les 4 col·leccions, cerca semàntica directa i glossari jurídic andorrà.

### 3. Ingesta de nous documents i taules PDF d'Estadística / Comuns

```bash
cd backend
# Extreure taules estructurades en Markdown d'un PDF estadístic (evita errors de columnes d'anys):
.venv/bin/python scripts/ingest_cli.py parse-pdf ruta/al/document.pdf --out taules.json

# Indexar un fitxer JSON validat contra els esquemes Pydantic de les 4 col·leccions:
.venv/bin/python scripts/ingest_cli.py ingest-json ruta/al/corpus.json
```

---

## Desplegament a Railway (app independent en 1 sol servei)

El repositori inclou [Dockerfile](Dockerfile), [start.sh](start.sh) i [railway.json](railway.json) per desplegar **Frontend (Next.js 16 standalone) + Backend (FastAPI)** dins un únic servei de Railway, amb proxy intern `/api/*` → FastAPI i healthcheck a `/api/health`.

Variables d'entorn recomanades a Railway (**Variables**):

```env
OPENAI_API_KEY=sk-...
DEEPINFRA_API_KEY=...
EMBEDDING_PROVIDER=auto
DEEPINFRA_EMBEDDING_MODEL=BAAI/bge-m3
DEEPINFRA_EMBEDDING_DIM=1024
RERANK_PROVIDER=auto
DEEPINFRA_RERANK_MODEL=Qwen/Qwen3-Reranker-4B
QDRANT_MODE=remote
QDRANT_URL=https://xxxx.cloud.qdrant.io
QDRANT_API_KEY=...
QDRANT_COLLECTION_BOPA=normativa_chunks
QDRANT_COLLECTION_JUSTICIA=jurisprudencia_chunks
RSSAND_API_URL=https://actualitat-juridica.up.railway.app
```
