# ADR 0006: The lawyer's own documents, earlier orders and the High Court

Status: accepted for the v0.1 pilot (December 2026), from the first advocate feedback on the chat page.

## Context
Lawyers rarely start from the FIR alone. They often have:
- a draft of their own, in Word or typed out;
- a remand report;
- after bail is refused, the order that refused it.

A second petition, usually in the High Court, must disclose that order and answer the reasons it gave. The chat page took one FIR and wrote a Sessions Court petition from it.

## Decision
- **Several files at once.** The start screen takes up to 8 files (PDF or Word), plus a draft typed or pasted into the page.
  - Each file is classified by rules (police FIR form, petition, order, remand report), and the lawyer can override the guess.
  - No AI is used to classify. The first FIR is the case; a second FIR is reported and not used.
- **The lawyer's own draft can be checked, or restructured.**
  - *Check and improve it* keeps the lawyer's wording. It runs the citation verifier and the figure check against the FIR (no AI). With the FIR, the AI also reviews each paragraph against it, and the code checks every quote it gives. The AI suggests at most five improvements; each is a one-click request that makes a new version through the normal revise path.
  - *Restructure it* writes a full petition, using the draft as the source of the advocate's facts and arguments. The heading, parties and prayer still come from the rules.
  - Without the FIR, only the citations and the bail provision are checked, and the page says so.
- **Earlier orders.**
  - The AI reads the order: court, number, date, result and each reason with a quote. Reasons whose quote is not in the order are dropped, and the page says how many were dropped.
  - The verified reasons go into the drafting prompt, and each must be answered. Where the papers give no answer, the draft gets the blank [what has changed since the earlier order].
  - The earlier-application paragraph discloses the order, and the filing checklist asks for its certified copy.
- **The High Court.**
  - The court is a choice on the start screen and on the facts card. When an order shows that a Sessions or District court refused bail, the page pre-selects the High Court; the lawyer confirms it, as for the law version (F1).
  - The High Court cause title is built by rules: the court heading, CRIMINAL PETITION No., the State represented by its Public Prosecutor, and Place: Hyderabad. It is to be confirmed with the advocate (F-list).
- **Documents added later, in chat.** A clip in the chat box adds papers to the case at any point, for example a note of grounds or the order once it arrives. Drag and drop works too.
  - Papers join the case, so every later change can use them (at most 8 per case, each cut to 20,000 characters in the prompt). The same FIR again, or a second copy of a paper, is not added twice. A different FIR is refused: that is a new case.
  - With nothing typed, the assistant offers one-click requests such as "Add the grounds in grounds-note.docx". With an instruction, it carries it out at once.
  - A ground taken from a paper quotes it. The code finds the quote in the FIR first, then in the papers, and records which one it is in. The lawyer can open the page it came from.
  - Figures in a paper count as known, so they are not marked.
  - An FIR added to a draft that was checked without one offers *Check my draft against this FIR*.
  - The papers are saved with the drafts in the browser, so they survive a reload and are erased with the drafts on download.
- **Nothing new is stored on the server.** The documents travel with each request, as the FIR does (ADR 0004). A draft brought without an FIR is saved in the browser under a hash of its text, and is erased on download or after 7 days like any other.

## Consequences
- More text reaches the AI per request: own draft up to 30,000 characters, and other papers up to 20,000 each, at most five.
- The classifier is a set of patterns, so an unusual document can be guessed wrong. The lawyer can correct the guess before starting.
- The High Court format follows one state's High Court for now.
