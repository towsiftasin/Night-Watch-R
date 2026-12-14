# Night Watch — Architecture & Workflow Diagrams

All diagrams are Mermaid; GitHub and VS Code (with the Markdown Preview
Mermaid extension) render them inline. They describe the code in `main.py`,
`sequencer.py`, `processor.py`, `rule_engine.py`, `rule_compiler.py`,
`features.py` and `ledger.py` exactly as deployed.

---

## 1. Overall system architecture

```mermaid
flowchart TB
    subgraph Grader["Grader (Problem Statement §5)"]
        G1[GET /health]
        G2[POST /decide]
    end

    subgraph Service["Night Watch service (Render, HTTPS)"]
        F1[FastAPI app - main.py]
        V[validation.py<br/>Envelope + field rules §7]
        SQ[sequencer.py<br/>order · duplicates · gap timer]
        PR[processor.py<br/>money pipeline §10]
        RE[rule_engine.py<br/>operators · ordering · stop]
        RC[rule_compiler.py<br/>English → compiled rule]
        FX[features.py<br/>49 features · 8 built-ins]
        KW[keywords.py<br/>PDF §2 keyword table]
        LG[ledger.py<br/>balances · holds · freeze]
        HI[history.py<br/>processed events in seq order]
        SS[session.py<br/>one Session per session_id]
    end

    G1 -->|HTTPS| F1
    G2 -->|HTTPS| F1
    F1 --> V --> SQ --> PR
    PR --> LG
    PR --> HI
    PR --> RE
    RE --> FX --> HI
    RE --> KW
    PR --> RC
    RC --> KW
    SQ --> SS