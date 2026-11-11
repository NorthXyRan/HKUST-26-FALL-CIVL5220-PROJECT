# Revit side (runs on the Windows machine with Revit 2025)

| Folder | Status | What |
|---|---|---|
| `text2mbl_csharp/` | ✅ copied | Original Text2MBL C# library (`Module`, `Unit`, `Room`, `Utils`, `MainClass`), Revit **2022** API, .NET Framework 4.8. Reference only, do not edit. |
| `RevitBridge/` | ⬜ to do (task B2) | Revit **2025** add-in (.NET 8): ported library, an interpreter for the program AST, an HTTP listener with `ExternalEvent`, and per-run `TransactionGroup` → snapshot JSON → `RollBack`. |

Porting notes:
- The library only uses `Wall.Create`, `Floor.Create`, `Document.Create.NewRoom`, `NewRoomTag`,
  `NewRoomBoundaryLines` and `NewFamilyInstance`. All of these still exist in 2025, so the port is a recompile.
- These names are hard-coded and must exist in the template: level `Level 0`, wall type `Wall-Ret_152.4`,
  floor type `Floor_Timber_22Cbd-225Joist`, door family `Doors_IntSgl` (810 mm).
- The snapshot JSON must match `framework/sim/snapshot.py`, so that the Python verifier works on either back-end.
