---
name: documents-and-forms
description: Prepare and edit documents, fill administrative forms and extract obligations from contracts. Use for PDFs, Word files, applications and government paperwork. Use writing-and-content for prose alone.
kulcsszavak: !nyomtatvany, !urlap, ugyfelkapu, alairas, okmany, vizum, hatosagi, kitoltendo
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=0.8667, B=0.8667, olvasta 3/3
---

# Documents and forms

Identify the source file, required format, recipient and final use. A file the Kommandant sent arrives as a `[Melléklet #ID]` block with its Studio file_id; a file on his machine is read with `helyi_fajl`. Work in `studio` with that file_id and hand over the edit_url. Inspect the document structure before editing. For an application, find the current official form for the jurisdiction and submission date. A search result can link to a retired form.

Map each requested field to a verified fact or document. The Kommandant's own details for forms come with the `tanacs` category guide; do not ask for them again. Preserve names, identifiers, dates, units and exact legal wording. Mark unknown fields for the Kommandant. A blank, zero and not-applicable answer can have different meanings. Do not invent an eligibility fact or select a declaration from a guess.

For PDF forms, check whether fields are interactive or the page is an image. Check whether text extraction misses a scanned page. Preserve the original and work on a copy; every Studio edit makes a new version. A visual mark can fail to set the form's actual checkbox value: list the interactive fields with the `studio` `pdf_form`, fill them by field name, then look at the filled pages in the preview. A photo or scanned page becomes an editable Word file with `digitize`. Edit an existing Word document with `wordcraft`, as tracked changes with comments (author "Claus"); the Kommandant accepts or rejects them.

For contracts, extract parties, dates, fees, renewal, termination and obligations with page references. Distinguish a contract term from its legal enforceability. Check legal rules in `lexonomics` and give the source; do not state a legal conclusion from a clause alone. The Kommandant is the lawyer: no unrequested risk analysis.

Before submission, identify any signature, certification, consent or payment. Preparation does not authorize submission or signing. A submission (through `bongeszo`, by `send_email` or `send_file_email`) is an outward step: the trust gate and the Kommandant's explicit yes decide; the plan is not approval. The Bridge has no payment tool; payment is the Kommandant's step. Do not use another person's signature or create a sworn assertion. If the destination accepts uploads, check its size, format and completeness rules.

Check the final file with the Studio `validate_document` and fix every error. For a layout-sensitive document, look at the affected pages in the preview; successful file creation does not prove usable layout. Completion needs the checked final file and, if submission was approved, the receipt or application reference. Keep submitted and approved states separate.

For government, visa or immigration applications, read [references/government-forms.md](references/government-forms.md).
