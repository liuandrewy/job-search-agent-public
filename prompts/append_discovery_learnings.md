# Post-Sprint: Append Learnings to Coverage Analysis

> **Run this after completing any discovery sprint or pipeline analysis session.**
> This is a lightweight append-only task — do NOT rewrite the existing document.

## Instructions

1. **Read** `docs/discovery_coverage_analysis.md` in full.

2. **Analyze your session** and identify anything that updates the document:

   **Source health changes:**
   - Did any source produce notably more or fewer results than expected?
   - Did any source fail, time out, or return errors?
   - Did you find a new source that isn't listed?
   - Did a newsletter publish a new edition? What was the yield?

   **New issues:**
   - Did the pipeline miss jobs it should have caught?
   - Did you find companies on unsupported ATS platforms?
   - Were there repeated fetch failures at specific domains?
   - Did you discover new dead boards or stale companies?

   **Overlap observations:**
   - How many of the jobs you found were already in the DB (duplicate of pipeline)?
   - How many were genuinely new (new company or custom ATS)?
   - Which rounds produced the most unique value vs most waste?

   **Resolved issues:**
   - Did any previously-flagged issue get fixed this session?
   - Did a source that was "possibly dead" come back?

   **Coverage gap signals:**
   - Did you encounter companies that should be tracked but aren't?
   - Did you find roles at custom ATS companies (Google, Meta, Amazon, etc.)?
   - Were there job categories or locations the pipeline is systematically missing?

3. **Append an update entry** at the bottom of the document (before any trailing whitespace), using this format:

```markdown
### Update: [Sprint Variant] #[Number] — [Date]
**Session:** [Austin/SFNY/Seattle/AI PM/Pipeline/Other]
**Key findings:**
- [Most important observations — things that change our understanding of coverage]
**New issues discovered:**
- [Problems found this session that aren't already documented above]
**Resolved issues:**
- [Issues from the doc that are now fixed, or can be marked resolved]
**Source health changes:**
- [Any changes to source status, yield, or reliability]
**Numbers:**
- Jobs found: [N] | New companies: [N] | Already tracked: [N]
- Estimated overlap with pipeline: [N]%
- Token usage: ~[N] estimated
```

4. **Also update the Source Coverage Map tables** at the top of the document if you have concrete data that changes the numbers (e.g., new job counts, new companies tracked, a source reactivated).

5. **Do NOT:**
   - Rewrite existing sections or other sessions' entries
   - Remove issues that haven't been verified as resolved
   - Change the document structure
   - Add speculative recommendations (put those in the sprint report instead)

6. **Save the file.** That's it — keep this lightweight.
