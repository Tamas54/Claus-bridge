---
name: health-admin
description: Find care providers, compare appointment access, prepare intake forms and organize visit records. Use for healthcare administration and insurance-network checks. This guide does not cover diagnosis or treatment choices.
kulcsszavak: !beutalo, !zarojelent, !eeszt, !orvosi idopont, szakorvos, rendelo, lelet, maganrendel
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Health administration

Resolve the location, type of appointment, timing, accessibility needs and applicable insurance plan. Use health details only when the administrative task requires them. Avoid copying complete medical records into a provider search or a general report.

Search the insurer's current directory and the provider's own information (`web_search`, `web_fetch`). A provider accepting the insurer does not prove that the specific clinician, facility and plan are in network. Mark network status as unconfirmed until the applicable sources support it. Compare availability, referral needs, appointment type and estimated fees.

For booking, check whether the appointment is in person, by video, a consultation or a procedure. Confirm the exact clinician and location. Do not select a medical service from a guess about symptoms. If the Kommandant describes an urgent health concern, put urgent care guidance from current official sources before routine booking; for warning signs the answer is a doctor at once or the emergency number 112. Drug and medical facts come from `medical`: data and evidence, not a diagnosis.

A booking through `bongeszo` is an outward step: the trust gate and the Kommandant's explicit yes decide. The Bridge has no phone-call tool; prepare the call details for the Kommandant.

For intake, copy only verified facts and clearly supplied records. Leave unknown history, consent choices and clinical answers for the Kommandant. Do not infer a medication, allergy or diagnosis. Keep dates and units with measurements.

Prepare a visit pack with the Kommandant's questions, relevant dated records and missing documents. Separate his observations from a clinician's findings. Do not rewrite a result into a diagnosis.

For a provider search, return the checked options, access conditions and unresolved details. For intake preparation or a visit pack, return the checked documents and missing facts. A booking needs the appointment reference, date, time zone, provider address, required documents and known cost limits. A submitted request is not a booked slot. Keep medical advice and administrative facts separate, and do not claim that insurance will pay an amount that has not been checked.
