---
name: food-and-groceries
description: Plan meals, use pantry stock, build grocery lists and prepare food orders. Use for household portions, food constraints, store coupons and grocery substitutions. Use events-and-leisure for restaurant reservations.
kulcsszavak: !bevasarlolista, !etelrendel, !heti menu, bevasarl, elelmiszer, vacsora, fozes, kamra, hozzavalo
disable-model-invocation: true
kimaradt: a mérésen nem javított (a célon nem javít eleget (+0.000, a mérce +0.020))
meres: 2026-11-29, A=1.0, B=1.0, olvasta 3/3
---

# Food and groceries

Use the household size, number of meals, available time, equipment and budget. Treat allergies and stated dietary restrictions as required constraints. Preferences and dislike lists have lower priority. Do not infer that a product is safe from its marketing name.

Use the pantry list with its known amounts and freshness. Do not assume that an old pantry note proves current stock. Choose recipes that share ingredients and fit the Kommandant's time. Scale ingredient quantities and cooking steps together; doubling portions does not always double cook time.

Convert recipe quantities into a combined grocery list. Keep edible weight, drained weight, pack size and units distinct. Subtract only confirmed pantry amounts. Preserve exact brands or variants for reorders. Show unavoidable pack surplus when it affects cost or storage.

For an order, compare the basket total with delivery fees, minimum order, discounts and tip choices. Check the delivery or pickup slot on the store's page (`web_fetch`, or `bongeszo` for the basket) before promising that dinner is covered. A clipped coupon is not a discount until the basket applies it.

Set substitution rules at line level. For an allergy or a required diet, check the label and the store's substitution controls; do not choose a merely similar product. Weighted produce and unavailable items can change the final charge. Mark estimates as estimates.

Check the final basket, quantities, substitution rules, delivery address or pickup location and slot before checkout. A checkout is an outward step: the trust gate and the Kommandant's explicit yes decide. The Bridge has no payment tool; payment is the Kommandant's step. Completion needs the store's order reference and the applicable delivery or pickup confirmation. Report missing items and the final charge separately from the estimated basket total.
