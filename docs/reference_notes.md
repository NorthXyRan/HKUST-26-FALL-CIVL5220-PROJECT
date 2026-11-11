# Reference notes for the multi-agent framework

Group 9 · CIVL5220 · compiled 2026-11-11 from the papers, their code repos, and our own repo.
Every claim below was read from the paper or code; items marked **(unverified)** were not.

---

## 0. TL;DR for framework design

1. **Decided (2026-11-11): the action language is Text2MBL's relational API**, with its 396 human-annotated
   records as gold data (see [framework_design.md](framework_design.md) §1).
   `pipeline/pdf2json.py` currently emits a coordinate API that does *not* exist in the Text2MBL library
   (`CreateRoomAtCoordinates`, `CreateWindowAtCoordinates`, …). Its `make_record` will be switched to Text2MBL calls,
   and the pipeline is used for an unseen 2025–26 test set.
2. **No paper has our acceptance gate.** Text2BIM appends patches to the live model with no rollback and no
   check that previously passing rules still pass; PSDL accepts any edit that lowers *total* loss; ArtiCAD uses
   VLM verdicts. "Accept a patch only if no previously satisfied hard constraint regresses, else roll back"
   is a genuine contribution.
3. **Motivating evidence exists, with exact sources** (Text2BIM v2 §8.3 Fig. 11b — agent deletes walls to clear
   clashes; §8.5 — local edits ignore propagation to adjacent components; §6.3 Fig. 7 — saw-tooth issue counts).
4. **Text2MBL's `utils/coordinate.py` only handles module/unit/room boxes** (no doors or holes), and it has a bug
   in the `Unit(direction)` case. Our own simulator (`framework/sim/`) replaces it. It covers doors, holes,
   split and merge, and runs on macOS. Real Revit is used only for validation.
5. **Hybrid repair**: try cheap deterministic parameter search first (PSDL), escalate to the LLM only for
   structural changes. PSDL: LLM self-repair was >10× slower and left 5.7 vs 1.1 errors/scene.

---

## 1. Wei & Li — Text2MBL (NeurIPS 2025) — our base

- Paper: https://arxiv.org/abs/2509.23713 · Authors: Yinyi Wei, Xiao Li (HKU). Code+data: https://github.com/CI3LAB/Text2MBL
  (single commit, **no LICENSE file** → all rights reserved by default; ask before redistributing data).
- **Task**: NL description (dimensions in mm + relations like "north of, aligned east") → C# action sequence.
- **Data**: 198 real designs from the HK BD *pre-accepted MiC* list × 2 hand-written descriptions = 396 pairs;
  split by design 7:1:2 → 276/40/80. Plus synthetic data (1,380 partially synthetic, 3,000 fully synthetic).
  Same BD source as our `datasets/mic/raw_pdfs/` — **check overlap with our 96 PDFs to avoid train/test leakage.**
- **Record**: `{"id": "concrete_71_d1", "description", "code", "coordinate"}`; coordinate string has
  `MODULE:` / `UNIT:` / `ROOM:` sections, items `[name|x coordinate=..|y coordinate=..|length=..|width=..]`,
  (x, y) = bottom-left, length along x/east, width along y/north.
- **C# library** (`namespace NL2CMBL`, Revit 2022 API, compiled add-in `MainClass : IExternalCommand`,
  generated code pasted at `// code here`; no runtime compilation):
  - `new Module(name, point, length, width)` · `new Module(name, module, direction, length, width, alignment, offset_direction, offset)`
  - `new Unit(name, modules)` (+ variants with points / direction+dimensions)
  - `new Room(...)` — 8 overloads: whole module, whole unit, by direction+dimension, by corner+size, relative to another room…
  - `Utils.CreateDoorForModule/ForRoom(…, direction, alignment, offset, set, set_dimension)`, `…OnMidpoint…`,
    `Utils.CreateHole(module, direction, alignment, offset, dimension)` (passage = wall split, not a Revit Opening),
    `Utils.SplitModule(module, direction, ratio)`, `Utils.MergeModules(modules)`.
  - Hard-coded: level `"Level 0"`, wall type `"Wall-Ret_152.4"`, floor `"Floor_Timber_22Cbd-225Joist"`,
    door family `"Doors_IntSgl"` (810 mm). 2D only: no wall height, slab thickness, windows.
  - Each element is created in **its own Transaction** → to roll back a patch we must wrap calls in a `TransactionGroup`.
- **Models**: Qwen2.5 (Instruct / Coder / Math, 0.5–7B) with LoRA r=64; gpt-4.1(-mini) prompted.
- **Metrics** (Revit is *never* run in their evaluation): compile rate (regex line parser), pass rate
  (exact-match lines), instance/argument F1, IoU via the Python simulator.
  Best: Qwen2.5-Coder-7B positional — compile 99.0, pass 79.25, IoU 98.43. gpt-4.1 prompted: pass 22.5, IoU 90.0.
- **Their stated gap = our opening**: errors are wrong argument order, wrong structure/sequencing,
  hallucinated arguments/functions; App. H *proposes* "post-generation validation and correction" but does not
  implement or evaluate it.

## 2. Du et al. — Text2BIM (arXiv 2408.08054; v2 Jul 2025) — the "unrestricted repair" baseline

- Code: https://github.com/dcy0577/Text2BIM (MIT). Platform: **Vectorworks** + **Solibri** (not Revit).
  v1 and v2 differ in models/agents — cite v2.
- Agents: Instruction Enhancer (v1: Product Owner) → Architect (structured text plan in mm) → Programmer
  (Python over 26 tools that return UUIDs) → Reviewer (reads Solibri BCF issues, proposes patches).
- Loops: self-reflection on exceptions (≤3 tries) and quality loop (IFC → Solibri 30 rules → BCF → patch, ≤3 rounds).
- **No rollback, no acceptance check**: patches are appended (`code_result += fix_code_result`); full rebuild
  avoided because UUIDs change. No single-agent baseline or ablation.
- Evidence for our gap: §8.3 Fig. 11(b) agent deletes wall parts to clear clashes (issue count ↓, integrity ↓);
  Fig. 11(a) agent rewrites the model → new conflicts; §8.5 local changes "without considering the propagation";
  §6.3 Fig. 7 saw-tooth issue counts. Agents solve Class-1 issues but fail Class-3 ("which wall to move, which way?").
- Metrics to borrow: rule pass rate, issues per round (+ our "newly violated" count), expert adherence, CodeBERTScore.

## 3. Hu et al. — SceneCraft (ICML 2024) — constraints as scored relations

- https://arxiv.org/abs/2403.01248 · no official code.
- Relational bipartite scene graph (assets, relation nodes, edges); 11 relation types; each relation has a
  scoring function in [0,1]; layout = argmax Σ scores; appendix solver is a perturb-and-revert hill-climb.
- Inner loop: GPT-4V critic revises constraints/functions; outer loop: library learning across queries.
- Ablation: removing the inner loop costs 38.4 constraint-score points.
- Borrow: one scoring function per *soft* constraint; hard ones as pass/fail; relation edges = dependents set.

## 4. Shui et al. — ArtiCAD (arXiv 2604.10992) — contracts

- No code. Design Agent declares parts + **connector contracts** (typed frames + joint types) *before* geometry;
  deterministic plan validation (tree structure, DOF sum); parts generated independently given contracts;
  assembly is solver-based (no LLM).
- Repair: an LLM router classifies failures as CODE (regenerate the part) vs DESIGN (replan) and splits parts
  into keep / regenerate / new sets. "Derive" mechanism: repeated parts = source + transform.
- Ablation: late prediction (no contracts) drops success 100% → 89.2%.
- Borrow: typed constraints fixed at plan time with `source_req_id`; deterministic plan validation; force a tree
  (single owner for shared walls); CODE vs DESIGN routing; keep/regenerate manifest; Derive for repeated modules.

## 5. Gumin et al. — PSDL program search (SIGGRAPH Asia 2025) — LLM-free local repair

- https://arxiv.org/abs/2510.16147 · code https://github.com/mxgmn/ImperativeScene (MIT).
- Programs express **relations** (`chair.max.x = table.min.x - 0.1`), shared variables, loops.
- Typed errors (OUT_OF_BOUNDS, OVERLAP, DOOR clearance, STANDING, MOUNTED…) each carry the involved object ids.
- Repair = greedy search over two edit types only: scale numeric constants (×4^U), switch cardinal directions.
  Influence table restricts edits to constants that move problematic objects. Sizes are never edited.
- Key result: gradient descent / flat search remove *more* errors but break relations; judges prefer PSDL.
  LLM self-repair: 106.7 s and 5.7 errors left vs PSDL 9.3 s and 1.1.
- Borrow: closed edit vocabulary (offsets, alignments, directions; freeze brief-given sizes); include ancestors'
  shared parameters in the candidate set; empirical influence table; measure **relation preservation**,
  not just error count; lexicographic ranking (gate → soft loss → displacement).

---

## 6. Part 1 data pipeline — state as of 2026-11-11

| Step | File | Status |
|---|---|---|
| Download BD MiC `_GL` PDFs (steel + concrete) | `pipeline/get_mic.py` → `datasets/mic/raw_pdfs/` (96 PDFs, 54 MB) | done |
| Split sheets into drawing panels | `pipeline/split_mic.py` → `datasets/mic/panels/` (621 panels, 629 MB) | done; splits imperfect (e.g. module-dimension strips land in their own panel) |
| Vision-LLM extraction → layout JSON → C# | `pipeline/pdf2json.py` → `datasets/mic/extracted/` | code done; **no output on GitHub as of 2026-11-11** (no branches/PRs/forks either); emits non-Text2MBL API |

Gap between `pdf2json.py` output and proposal Part 1 ("execution-validated text-to-BIM dataset"):
1. No dataset produced/pushed yet.
2. `code` uses invented coordinate API → cannot run on the Text2MBL library; windows/wall height unsupported there.
3. `description` is the vision model's summary + appended defaults, not a design brief; no detailed vs
   partially specified brief pairs yet.
4. Structured requirement graph is implicit in the `Layout` JSON (modules/rooms/openings with hosts) but adjacency
   and door connectivity are not materialised.
5. `revit_validated: false` everywhere — no execution validation.
6. Splits must be by source design (PDF), since mirrored variants of one design appear on the same sheet.

`pdf2json.py` notes: OpenAI Responses API (`gpt-5.5` default) with strict pydantic schema; geometry carries
`basis` (printed/derived/estimated/unknown) + evidence; deterministic `check_layout` + 1 LLM repair attempt;
C# generated by code, not by the LLM. Extracted geometry is absolute rectangles — no relations — so
converting to Text2MBL relational calls needs a small inference step (adjacency direction + alignment + offset).

## 7. Executing in Revit (as of Nov 2026)

Revit runs only on Windows. Our development machine is macOS (Apple Silicon).

**Running real Revit**
- Use a teammate's Windows PC, or Parallels + Windows 11 on the Mac. Revit 2027 officially supports this,
  but without accelerated graphics.
- **Model reset per run.** Text2MBL commits each element in its own Transaction, so wrap the whole program in a
  `TransactionGroup`. Then `Regenerate()`, export a snapshot, and `RollBack()`. This also gives the rollback for
  rejected patches.
- **Pitfalls to handle:**
  - Always check `TransactionStatus`.
  - Suppress warning dialogs ("room not enclosed", overlapping walls) with an `IFailuresPreprocessor` and
    `DialogBoxShowing`.
  - `ExternalEvent` may wait for Revit focus or mouse movement **(reported in forums)**.
  - Loops in LLM code can freeze Revit: reject them statically.
  - Assemblies loaded at runtime never unload on Revit ≤2024, so restart Revit every few hundred runs.
  - Text2MBL hard-codes the type names `Level 0`, `Wall-Ret_152.4` and `Doors_IntSgl`. The template must contain them.

**Bridge from Python agents to Revit**
- Option A: a thin custom add-in, modelled on the MIT `ExecuteCodeEventHandler` in
  https://github.com/mcp-servers-for-revit/mcp-servers-for-revit.
  - Pieces: HttpListener → queue → `ExternalEvent` → Roslyn compile against the Text2MBL DLL →
    `TransactionGroup` → snapshot JSON → `RollBack`.
- Option B: an existing MCP server.
  - https://github.com/bimwright/rvt-mcp (Apache-2.0, active, C# `send_code` via Roslyn, stored helper
    modules, rollback on failure; local pipe only).
  - https://github.com/LuDattilo/revit-mcp-server (MIT, C# over TCP :8080, so it can be reached from the Mac).
- Python-only alternatives (do not fit our C# output): pyRevit 7 Agent Runtime (experimental), and pyRevit
  Routes (HTTP :48884).
- APS Automation API for Revit:
  - Cloud and Mac-friendly, but each job is a fresh batch process.
  - Free tier is 5 Revit-hours per month; paid is about $15/h; no education tier found.
  - Good only for a demo, not for the agent loop.

**Fallback on macOS without Revit**
- Develop on macOS against a mock and only validate in Revit. Two mock options:
  1. Python simulator covering doors and holes (done: `framework/sim/`).
  2. Write a C# mock of `Module`/`Unit`/`Room`/`Utils` with the same signatures, run with `dotnet-script`, that
     records walls, rooms and doors to the same snapshot JSON.
- Run deterministic checks on the snapshot with shapely: overlaps, containment, door-on-wall, room connectivity
  graph, areas versus the brief.
- The mock will not reproduce Revit's wall joins, room boundaries or warnings. Calibrate it against real Revit
  on a sample of programs.
