# Codebase Intelligence RAG — AI Coding Agent Project Specification

## 1. Project Overview

Build a production-style **Codebase Intelligence RAG** system.

The system accepts a Git/GitHub repository, analyzes the source code and repository structure, indexes meaningful code units into a vector database, builds a graph of relationships between code elements, and provides an AI developer assistant that answers questions about the repository using hybrid retrieval, reranking, graph expansion, and an LLM.

The system must provide evidence-backed answers with precise file and line-level citations.

### Core idea

This is NOT a generic PDF/document RAG chatbot.

It is an AI system that can understand a software repository and answer questions such as:

- What does this project do?
- Explain the overall architecture.
- Where is authentication implemented?
- What happens when a user logs in?
- Trace the execution flow of `process_payment()`.
- Which functions call `authenticate_user()`?
- What files depend on `UserService`?
- If I modify this function, what parts of the project may be affected?
- Which tests cover this function?
- Where should I implement Google OAuth?
- Why could this authentication error occur?

The system should retrieve relevant code, understand relationships between code elements, reason over the retrieved evidence, and cite the exact sources used.

---

# 2. High-Level Architecture

The project has two major pipelines.

## Pipeline A — Repository Understanding / Ingestion

```text
GitHub/Git Repository
        ↓
Repository Loader
        ↓
File Discovery + Filtering
        ↓
Language Detection
        ↓
Code Parser
        ↓
Code Structure Extraction
        ↓
Semantic Code Chunking
        ↓
Embedding Generation
        ↓
Vector Database
        ↓
Code Relationship Extraction
        ↓
Code Knowledge Graph
```

## Pipeline B — Question Answering

```text
User Question
        ↓
Query Analyzer
        ↓
Hybrid Retrieval
   ┌────┴────┐
   │         │
Vector     BM25
Search     Search
   └────┬────┘
        ↓
Candidate Fusion
        ↓
Reranking
        ↓
Graph Expansion
        ↓
Context Builder
        ↓
LLM
        ↓
Answer + Citations
```

## Overall System

```text
                         ┌──────────────────────┐
                         │   User / Developer   │
                         └──────────┬───────────┘
                                    │
                                    ▼
                         ┌──────────────────────┐
                         │       Web UI         │
                         │  Repository + Chat   │
                         └──────────┬───────────┘
                                    │
                      ┌─────────────┴─────────────┐
                      │                           │
                      ▼                           ▼
              Repository Ingestion          Chat / Query
                      │                           │
                      ▼                           ▼
              Repository Parser             Query Analyzer
                      │                           │
                      ▼                           ▼
                Code Chunker              Hybrid Retrieval
                      │                     /          \
                      ▼                    /            \
                 Embeddings           Vector Search    BM25
                      │                    \            /
                      ▼                     \          /
               Vector Database               ▼        ▼
                                       Candidate Results
                                              │
                                              ▼
                                          Reranker
                                              │
                                              ▼
                                       Graph Expansion
                                              │
                                              ▼
                                      Context Builder
                                              │
                                              ▼
                                             LLM
                                              │
                                     ┌────────┴────────┐
                                     ▼                 ▼
                                   Answer          Citations
```

---

# 3. What the System Actually Does

The system should behave like an AI assistant for an unfamiliar or large codebase.

For example, given:

```text
ecommerce/
├── backend/
│   ├── auth/
│   │   ├── login.py
│   │   └── jwt.py
│   ├── users/
│   │   └── users.py
│   ├── payments/
│   │   └── stripe.py
│   └── main.py
├── frontend/
├── database/
└── tests/
```

A user can ask:

> How does authentication work?

The system should identify relevant code and relationships:

```text
login()
   ↓
authenticate_user()
   ↓
verify_password()
   ↓
get_user()
   ↓
generate_token()
   ↓
return JWT
```

Then generate an answer explaining the flow and cite sources such as:

```text
auth/login.py:15-32
auth/service.py:20-45
auth/password.py:10-28
auth/jwt.py:8-24
```

The goal is to reduce the amount of manual repository exploration a developer needs to do.

---

# 4. Core Design Principle

Do NOT treat source code as plain text only.

Code has structure and relationships.

For example:

```python
class PaymentService:

    def process_payment(self, payment):
        validate_payment(payment)
        charge_card(payment)
        save_transaction(payment)
```

The system should understand:

```text
PaymentService
    │
    └── process_payment()
            │
            ├── CALLS → validate_payment()
            ├── CALLS → charge_card()
            └── CALLS → save_transaction()
```

This structural understanding should be used during retrieval.

---

# 5. Repository Ingestion

The user provides a repository URL or repository source.

Example:

```text
https://github.com/user/project
```

The backend should:

1. Validate the repository source.
2. Clone/download the repository.
3. Create a unique repository ID.
4. Record repository metadata.
5. Discover files.
6. Filter irrelevant files.
7. Detect programming languages.
8. Parse supported source files.
9. Create semantic code chunks.
10. Generate embeddings.
11. Store chunks in the vector database.
12. Extract code relationships.
13. Build/update the code knowledge graph.
14. Mark the repository as ready.

The ingestion process should preferably run as a background job for larger repositories.

---

# 6. File Filtering

Do not ingest every file blindly.

Ignore typical generated, dependency, cache, and binary content:

```text
.git/
node_modules/
venv/
.venv/
__pycache__/
dist/
build/
coverage/
target/
vendor/
*.lock
binary files
large generated files
```

Respect `.gitignore` where appropriate.

Initially support common source/documentation formats:

```text
.py
.js
.jsx
.ts
.tsx
.java
.cpp
.c
.h
.hpp
.go
.rs
.rb
.php
.sql
.md
.json
.yaml
.yml
.toml
```

The architecture should allow additional languages to be added later.

---

# 7. Repository Metadata

Store metadata such as:

```text
repository_id
repository_name
repository_url
default_branch
commit_hash
ingestion_status
created_at
updated_at
languages
file_count
chunk_count
```

Example:

```json
{
  "repository_id": "repo_123",
  "repository_name": "ecommerce",
  "default_branch": "main",
  "commit_hash": "abc123",
  "ingestion_status": "ready",
  "languages": {
    "Python": 72,
    "TypeScript": 20,
    "SQL": 8
  }
}
```

---

# 8. Code Parsing

Use a real parser rather than relying exclusively on text splitting.

Recommended technology:

**Tree-sitter**

The parser should extract concepts such as:

```text
Files
Imports
Classes
Functions
Methods
Interfaces
Structs
Enums
Variables
Decorators
API routes
Tests
Comments
Documentation
```

For Python, AST can also be used where useful.

Example:

```python
class UserService:

    def create_user(self, user):
        validate_user(user)
        save_user(user)
```

Extract:

```text
Class:
UserService

Methods:
UserService.create_user

Calls:
create_user → validate_user
create_user → save_user
```

---

# 9. Semantic Code Chunking

Do NOT use naive fixed-size token chunking as the primary strategy.

Chunks should represent meaningful code units.

Possible chunk types:

```text
file
class
method
function
interface
struct
enum
documentation section
configuration section
API endpoint
test
```

Example:

```text
Chunk ID: chunk_001
File: services/payment.py
Type: method
Symbol: PaymentService.process_payment
Start line: 5
End line: 15
Language: python
```

Each chunk should store the actual source code and rich metadata.

Example metadata:

```json
{
  "repository_id": "repo_123",
  "file_path": "services/payment.py",
  "language": "python",
  "symbol": "PaymentService.process_payment",
  "chunk_type": "method",
  "start_line": 5,
  "end_line": 15,
  "commit_hash": "abc123"
}
```

Where possible, preserve parent/child context.

For example:

```text
Class: PaymentService
Method: process_payment
```

The method chunk should know it belongs to `PaymentService`.

---

# 10. Embedding Pipeline

Generate embeddings for each meaningful code chunk.

Flow:

```text
Code Chunk
    ↓
Embedding Model
    ↓
Vector
    ↓
Vector Database
```

Store:

```text
embedding
source_code
metadata
```

The embedding layer should be abstracted so the embedding model can be changed without rewriting the entire application.

---

# 11. Vector Database

Use a vector-capable database.

Recommended options:

```text
Qdrant
```

or:

```text
PostgreSQL + pgvector
```

For each chunk, store:

```text
chunk_id
repository_id
file_path
symbol
language
chunk_type
start_line
end_line
content
embedding
commit_hash
```

Support filtering by:

```text
repository
language
file path
chunk type
branch/commit where applicable
```

---

# 12. Code Knowledge Graph

Build a graph representing relationships between code elements.

## Nodes

At minimum:

```text
Repository
Directory
File
Class
Function
Method
API Endpoint
Test
Module
```

## Relationships

At minimum:

```text
CONTAINS
DEFINES
IMPORTS
CALLS
USES
EXTENDS
IMPLEMENTS
TESTS
REFERENCES
```

Example:

```text
api/login.py
      │
      ├── IMPORTS → auth/service.py
      │
      └── CALLS → authenticate_user()
```

Another:

```text
authenticate_user()
       │
       ├── CALLS → get_user()
       ├── CALLS → verify_password()
       └── CALLS → generate_token()
```

The graph can initially be implemented with Neo4j or another graph database.

For an MVP, graph relationships may also be represented using relational tables, but the architecture should keep graph functionality modular.

---

# 13. Why the Code Graph Is Important

Normal vector RAG may retrieve only the most semantically similar chunk.

Suppose the user asks:

> Explain the complete login flow.

Vector search may retrieve:

```text
auth/login.py
```

But the graph can reveal:

```text
login()
   ↓
authenticate_user()
   ↓
verify_password()
   ↓
get_user()
   ↓
generate_token()
```

The system can retrieve those related nodes and provide a much more complete context.

This is called graph-enhanced or graph-aware RAG.

---

# 14. Query Processing

When a user asks a question:

```text
How does authentication work?
```

The query pipeline should:

1. Normalize the query.
2. Identify repository context.
3. Determine likely query intent.
4. Extract important keywords/entities if useful.
5. Create an embedding.
6. Run semantic search.
7. Run lexical/BM25 search.
8. Fuse the results.
9. Rerank candidates.
10. Expand through code graph relationships.
11. Build final context.
12. Send evidence to the LLM.
13. Generate an answer.
14. Attach citations.

---

# 15. Query Intent

Useful intent categories include:

```text
general_explanation
architecture
function_explanation
code_flow
dependency_analysis
impact_analysis
debugging
testing
implementation_guidance
file_lookup
```

Example:

```text
"What does process_payment do?"
→ function_explanation

"Trace the login flow."
→ code_flow

"What depends on UserService?"
→ dependency_analysis

"Explain the project architecture."
→ architecture
```

Intent classification can start simple and become more sophisticated later.

---

# 16. Hybrid Retrieval

Do not rely only on vector search.

Code contains exact identifiers, names, imports, class names, error messages, and API routes.

Use:

```text
Semantic Vector Search
        +
BM25 / Lexical Search
        ↓
Hybrid Retrieval
```

Example:

User query:

```text
Where is authenticate_user implemented?
```

Semantic retrieval can find conceptually related authentication code.

BM25 can directly match:

```text
authenticate_user
```

Combine both result sets.

---

# 17. Candidate Fusion

The retrieval layer should combine semantic and lexical scores.

Conceptually:

```text
final_score =
    semantic_weight * semantic_score
    +
    lexical_weight * lexical_score
```

Weights should be configurable.

Use deduplication so the same chunk is not returned multiple times.

The retrieval layer should initially retrieve a larger candidate set, for example:

```text
20–50 candidates
```

before reranking.

---

# 18. Reranking

The hybrid retrieval result should be reranked.

Flow:

```text
20–50 candidates
       ↓
Reranker
       ↓
Top 5–10 relevant chunks
```

The reranker receives:

```text
User Query
+
Candidate Code
```

and returns relevance scores.

This improves precision before the expensive LLM generation step.

The reranker should also be abstracted so it can be replaced.

---

# 19. Graph Expansion

After reranking, use the top relevant symbols to expand the context through the code graph.

Example:

```text
Retrieved:
authenticate_user()
```

Graph expansion:

```text
authenticate_user()
       │
       ├── CALLS → verify_password()
       ├── CALLS → get_user()
       └── CALLS → generate_token()
```

Retrieve the related definitions.

Graph expansion should be controlled to prevent context explosion.

Use configurable:

```text
max_depth
max_nodes
relationship_types
```

Example:

```text
max_depth = 2
max_nodes = 20
```

---

# 20. Context Builder

The context builder should produce structured evidence for the LLM.

Example:

```text
REPOSITORY:
E-Commerce Backend

USER QUESTION:
How does authentication work?

RELEVANT CODE:

[Source 1]
File: auth/login.py
Symbol: login
Lines: 15-32

<source code>

[Source 2]
File: auth/service.py
Symbol: authenticate_user
Lines: 20-45

<source code>

[Source 3]
File: auth/password.py
Symbol: verify_password
Lines: 10-28

<source code>

[Source 4]
File: auth/jwt.py
Symbol: generate_token
Lines: 8-24

<source code>

CODE RELATIONSHIPS:

login
  → CALLS authenticate_user
authenticate_user
  → CALLS verify_password
authenticate_user
  → CALLS generate_token
```

The context builder must preserve source IDs so citations can be mapped back to exact chunks.

---

# 21. LLM Generation

The LLM receives:

```text
System Instructions
+
User Question
+
Retrieved Evidence
+
Code Relationships
```

The LLM should be instructed to:

1. Answer using repository evidence.
2. Avoid inventing files, functions, classes, or behavior.
3. Distinguish evidence from inference.
4. Cite relevant sources.
5. Say when the repository does not contain enough evidence.
6. Prefer exact source references over vague descriptions.
7. Avoid dumping unnecessary code.
8. Explain code flows clearly.

Important rule:

**The LLM is not the primary search engine.**

Retrieval and graph systems find the evidence. The LLM explains that evidence.

---

# 22. Citation System

Every source chunk should contain:

```text
repository_id
file_path
start_line
end_line
symbol
commit_hash
```

The final answer should map source IDs to citations.

Example:

```text
Authentication begins in `auth/login.py`, where the login handler invokes
the authentication service. The authentication service verifies the password
and creates a JWT after successful verification.

Sources:
auth/login.py:15-32
auth/service.py:20-45
auth/password.py:10-28
auth/jwt.py:8-24
```

The frontend should make citations clickable.

Clicking:

```text
auth/login.py:15-32
```

should open the code viewer at the relevant lines.

---

# 23. Code Viewer

Build a code viewer in the frontend.

It should display:

```text
File tree
+
Source code
+
Line numbers
+
Highlighted citation range
```

Example:

```text
auth/login.py

15  def login(request):
16      user = authenticate_user(
17          request.username,
18          request.password
19      )
20
21      token = generate_token(user)
22      return token
```

When a citation is selected, automatically scroll to and highlight the relevant lines.

---

# 24. Main UI

Recommended interface:

```text
┌──────────────────────────────────────────────────────────────┐
│ Codebase Intelligence                                        │
├───────────────┬───────────────────────────┬──────────────────┤
│ Repository    │ AI Chat                   │ Code Viewer      │
│               │                           │                  │
│ 📁 backend    │ How does login work?      │ login.py         │
│ 📁 auth       │                           │                  │
│ 📁 users      │ AI response...            │ 15 ...           │
│ 📁 payments   │                           │ 16 ...           │
│ 📁 tests      │ Sources:                  │ 17 ...           │
│               │ auth/login.py:15-32       │ 18 ...           │
└───────────────┴───────────────────────────┴──────────────────┘
```

---

# 25. Repository Dashboard

For each repository, show:

```text
Repository name
Branch
Commit
Languages
Number of files
Number of functions
Number of classes
Number of tests
Number of chunks
Ingestion status
```

Example:

```text
Repository: ecommerce

Python       72%
TypeScript   20%
SQL           8%

Files:       142
Functions:   463
Classes:      87
Tests:       121

Status: Ready
```

---

# 26. Architecture Visualization

Add a feature that visualizes the discovered code relationships.

Example:

```text
API
 │
 ▼
Authentication Controller
 │
 ▼
Auth Service
 │
 ├── User Repository
 │       │
 │       ▼
 │    PostgreSQL
 │
 └── JWT Service
```

Allow users to explore:

```text
Files
Classes
Functions
Calls
Imports
Dependencies
```

This can be implemented after the core RAG pipeline works.

---

# 27. Core API Design

Suggested backend endpoints:

```text
POST   /repositories
GET    /repositories
GET    /repositories/{repository_id}
DELETE /repositories/{repository_id}

POST   /repositories/{repository_id}/ingest
GET    /repositories/{repository_id}/ingestion-status

POST   /repositories/{repository_id}/chat

GET    /repositories/{repository_id}/files
GET    /repositories/{repository_id}/files/{path}

GET    /repositories/{repository_id}/symbols/{symbol}
GET    /repositories/{repository_id}/graph

POST   /repositories/{repository_id}/search
```

Chat request:

```json
{
  "question": "How does authentication work?"
}
```

Chat response should contain:

```json
{
  "answer": "...",
  "citations": [
    {
      "file": "auth/login.py",
      "start_line": 15,
      "end_line": 32,
      "symbol": "login"
    }
  ]
}
```

---

# 28. Suggested Backend Structure

Use a modular architecture.

```text
backend/
│
├── app/
│   ├── main.py
│   │
│   ├── api/
│   │   ├── repositories.py
│   │   ├── ingestion.py
│   │   ├── chat.py
│   │   ├── search.py
│   │   └── graph.py
│   │
│   ├── ingestion/
│   │   ├── repository_loader.py
│   │   ├── file_filter.py
│   │   ├── language_detector.py
│   │   └── metadata.py
│   │
│   ├── parsing/
│   │   ├── parser.py
│   │   ├── tree_sitter_parser.py
│   │   └── symbol_extractor.py
│   │
│   ├── chunking/
│   │   ├── code_chunker.py
│   │   └── metadata.py
│   │
│   ├── embeddings/
│   │   └── embedding_service.py
│   │
│   ├── retrieval/
│   │   ├── vector_search.py
│   │   ├── bm25_search.py
│   │   ├── hybrid_search.py
│   │   └── reranker.py
│   │
│   ├── graph/
│   │   ├── graph_builder.py
│   │   ├── relationship_extractor.py
│   │   └── graph_search.py
│   │
│   ├── generation/
│   │   ├── context_builder.py
│   │   ├── prompt_builder.py
│   │   └── llm_service.py
│   │
│   ├── citations/
│   │   └── citation_service.py
│   │
│   ├── database/
│   │   ├── models.py
│   │   └── connection.py
│   │
│   ├── config.py
│   └── schemas.py
│
├── tests/
├── requirements.txt
├── Dockerfile
└── README.md
```

---

# 29. Suggested Frontend Structure

```text
frontend/
│
├── app/
│
├── components/
│   ├── RepositorySelector
│   ├── RepositoryDashboard
│   ├── ChatInterface
│   ├── Message
│   ├── Citation
│   ├── CodeViewer
│   ├── FileTree
│   ├── ArchitectureGraph
│   └── IngestionStatus
│
├── lib/
│   ├── api
│   └── types
│
└── README.md
```

Recommended frontend stack:

```text
Next.js
React
TypeScript
Tailwind CSS
```

---

# 30. Recommended Technology Stack

Use approximately:

| Component | Recommended Technology |
|---|---|
| Frontend | Next.js / React / TypeScript |
| Backend | FastAPI |
| Main Language | Python |
| Code Parsing | Tree-sitter |
| Vector DB | Qdrant or PostgreSQL + pgvector |
| Lexical Search | BM25 |
| Graph DB | Neo4j |
| Embeddings | Modern code/text embedding model |
| Reranker | Cross-encoder/reranking model |
| LLM | OpenAI or another strong LLM |
| Repository | Git/GitHub |
| Database | PostgreSQL |
| Background Jobs | Redis + Celery/RQ or equivalent |
| Containers | Docker |

Keep provider-specific implementations behind interfaces.

For example:

```text
EmbeddingProvider
LLMProvider
RerankerProvider
VectorStore
GraphStore
```

This allows components to be replaced later.

---

# 31. Development Phases

Do not implement the whole system in one step.

Build incrementally.

## Phase 1 — Basic RAG

Implement:

```text
Git repository
 ↓
File extraction
 ↓
Simple semantic chunks
 ↓
Embeddings
 ↓
Vector DB
 ↓
LLM
```

Goal:

The user can ask basic questions about the repository.

---

## Phase 2 — Code-Aware Parsing

Add:

```text
Tree-sitter
 ↓
Functions
Classes
Methods
Imports
```

Replace naive chunks with semantic code chunks.

---

## Phase 3 — Hybrid Retrieval

Add:

```text
Vector Search
+
BM25
 ↓
Hybrid Retrieval
```

Test whether retrieval improves.

---

## Phase 4 — Reranking

Add:

```text
Hybrid Candidates
 ↓
Reranker
 ↓
Top Relevant Results
```

---

## Phase 5 — Code Graph

Add:

```text
Functions
Classes
Files
 ↓
CALLS
IMPORTS
DEFINES
USES
TESTS
 ↓
Graph Database
```

---

## Phase 6 — Graph-Enhanced RAG

Combine:

```text
Vector Retrieval
+
Lexical Retrieval
+
Graph Expansion
```

Then send the combined evidence to the LLM.

---

## Phase 7 — Citations

Add:

```text
File
Line
Symbol
Commit
```

and clickable source references.

---

## Phase 8 — Professional UI

Build:

```text
Repository dashboard
Chat
File tree
Code viewer
Citation navigation
Architecture graph
Ingestion progress
```

---

## Phase 9 — Evaluation

Evaluate:

```text
Retrieval Accuracy
Answer Correctness
Citation Accuracy
Faithfulness
Latency
Token Usage
```

Create a benchmark question set for known repositories.

---

# 32. Evaluation Framework

Do not judge the system only by whether the UI works.

Create a test dataset:

```text
Question
Expected Files
Expected Symbols
Expected Answer
```

Example:

```text
Question:
Where is JWT token generation implemented?

Expected file:
auth/jwt.py

Expected symbol:
generate_token()
```

Measure:

### Retrieval metrics

```text
Recall@K
Precision@K
MRR
NDCG
```

### Generation metrics

```text
Answer correctness
Faithfulness
Citation correctness
Citation completeness
```

### System metrics

```text
Latency
Embedding cost
LLM cost
Token usage
```

This makes the project significantly stronger academically and professionally.

---

# 33. Important Engineering Requirements

## Repository isolation

A user's repository data must not accidentally appear in another repository's search.

Every vector and graph query must be scoped by:

```text
repository_id
```

---

## Version awareness

Track:

```text
commit_hash
branch
```

Citations should ideally correspond to the indexed commit.

---

## Incremental indexing

Do not re-index the entire repository every time it changes.

Future enhancement:

```text
Old Commit
    ↓
Git Diff
    ↓
Changed Files
    ↓
Re-parse Changed Files
    ↓
Update Vectors
    ↓
Update Graph
```

---

## Large repositories

Use background jobs.

Example:

```text
User starts ingestion
        ↓
API returns job ID
        ↓
Background worker
        ↓
Parse
        ↓
Embed
        ↓
Index
        ↓
Graph
        ↓
READY
```

The frontend should show:

```text
Analyzing repository... 42%
```

---

# 34. Error Handling

The system should gracefully handle:

```text
Invalid repository URL
Private repository without access
Unsupported language
Repository too large
Parser errors
Embedding API errors
Vector DB failures
Graph DB failures
LLM failures
Rate limits
Timeouts
```

A parser failure on one file should not necessarily stop the entire repository ingestion.

Log failures and continue where possible.

---

# 35. Security Requirements

Do not execute arbitrary repository code during ingestion.

The system should treat repository content as untrusted input.

Never automatically execute:

```text
package scripts
build scripts
shell scripts
unknown binaries
```

without explicit sandboxing.

Sanitize repository paths.

Prevent path traversal.

Limit:

```text
repository size
file size
number of files
ingestion time
LLM context size
```

Keep API keys on the backend and never expose them to the frontend.

---

# 36. MVP Definition

The first working version should include only:

```text
1. GitHub repository URL input
2. Repository cloning
3. File filtering
4. Python/TypeScript parsing
5. Semantic code chunking
6. Embeddings
7. Vector database
8. BM25
9. Hybrid retrieval
10. LLM answering
11. File + line citations
12. Basic chat UI
```

Once this works, add:

```text
13. Tree-sitter multi-language support
14. Reranking
15. Code graph
16. Graph-enhanced retrieval
17. Code viewer
18. Architecture visualization
19. Evaluation framework
20. Incremental indexing
```

---

# 37. Example End-to-End Execution

User adds:

```text
github.com/user/ecommerce
```

### Ingestion

```text
Repository
 ↓
1,200 files
 ↓
Filter
 ↓
420 relevant source files
 ↓
Tree-sitter
 ↓
6,200 symbols
 ↓
8,500 semantic chunks
 ↓
Embeddings
 ↓
Qdrant
 ↓
Extract relationships
 ↓
Neo4j
 ↓
READY
```

### User asks

```text
"Explain the payment flow."
```

### Retrieval

```text
Query
 ↓
Semantic Search
 ↓
BM25
 ↓
250 candidates
 ↓
Hybrid fusion
 ↓
Reranker
 ↓
Top 8 chunks
 ↓
Graph expansion
 ↓
Related payment functions
 ↓
Context Builder
 ↓
LLM
```

### Answer

```text
The payment flow begins at the POST /payments endpoint.
The request is validated by PaymentService, which then calls
the Stripe integration to create the charge. After a successful
payment, the transaction is persisted in the database.

Sources:
payments/routes.py:20-42
payments/service.py:15-63
payments/stripe.py:10-48
database/transactions.py:30-55
```

---

# 38. Example of Code-Flow Intelligence

User:

> Trace `process_payment()`.

The system should produce a structured flow such as:

```text
API Endpoint
     ↓
process_payment()
     ↓
validate_payment()
     ↓
charge_card()
     ↓
External Payment Provider
     ↓
save_transaction()
     ↓
Database
```

The graph and retrieved source code should support this explanation.

---

# 39. Example of Dependency Intelligence

User:

> What depends on `UserService`?

The graph should find:

```text
             UserService
                  ▲
                  │
     ┌────────────┼────────────┐
     │            │            │
    API         Auth         Admin
```

The system should list the relevant files/functions and cite them.

---

# 40. Example of Impact Analysis

User:

> If I change `authenticate_user()`, what could be affected?

The system should:

1. Find the symbol.
2. Traverse incoming `CALLS` relationships.
3. Find dependent functions.
4. Find dependent API endpoints.
5. Find related tests.
6. Return a structured impact analysis.

Example:

```text
authenticate_user()
       │
       ├── login()
       ├── refresh_session()
       └── admin_login()

Related tests:
       ├── test_login()
       ├── test_session()
       └── test_admin_auth()
```

Clearly distinguish direct dependencies from inferred/indirect dependencies.

---

# 41. What Makes This Project Strong

The project should demonstrate all of these concepts:

```text
✓ Document/code ingestion
✓ Code parsing
✓ Semantic chunking
✓ Embeddings
✓ Vector database
✓ Keyword retrieval
✓ Hybrid retrieval
✓ Reranking
✓ Knowledge graph
✓ Graph-enhanced RAG
✓ Context construction
✓ LLM generation
✓ Citation generation
✓ Code visualization
✓ Evaluation
✓ Incremental indexing
```

This is substantially more advanced than:

```text
PDF
 ↓
Chunks
 ↓
Embeddings
 ↓
Vector DB
 ↓
LLM
```

---

# 42. Non-Goals for the First Version

Do NOT initially attempt:

```text
Full autonomous coding agent
Automatic code modification
Automatic code execution
Automatic deployment
Automatic production debugging
Full compiler-level semantic analysis
Support for every programming language
```

Those can become future extensions.

The first goal is:

> **Reliable repository understanding and evidence-backed question answering.**

---

# 43. Final Product Definition

The completed product should allow a developer to:

```text
1. Connect a Git repository.
2. Wait while the repository is analyzed.
3. See repository statistics.
4. Ask natural-language questions.
5. Retrieve relevant code using semantic + lexical search.
6. Rerank results.
7. Follow code relationships through a graph.
8. Generate an evidence-based explanation.
9. See exact file/line citations.
10. Click citations to inspect source code.
11. Explore architecture and dependencies.
```

The final system is essentially:

```text
             SOFTWARE REPOSITORY
                     │
                     ▼
             CODE UNDERSTANDING
                     │
          ┌──────────┴──────────┐
          ▼                     ▼
      VECTOR INDEX          CODE GRAPH
          │                     │
          └──────────┬──────────┘
                     ▼
             HYBRID RETRIEVAL
                     │
                     ▼
                 RERANKING
                     │
                     ▼
              GRAPH EXPANSION
                     │
                     ▼
              CONTEXT BUILDER
                     │
                     ▼
                    LLM
                     │
              ┌──────┴──────┐
              ▼             ▼
           ANSWER       CITATIONS
                            │
                            ▼
                     FILE + LINE
```

## Primary success criterion

A developer should be able to give the system an unfamiliar repository and ask:

> **"How does this codebase work?"**

and receive a useful, accurate, evidence-backed answer that allows them to understand the system without manually searching through hundreds or thousands of files.
