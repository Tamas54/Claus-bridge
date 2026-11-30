"""A felhős Faber (Opus-prompt 09): külön Railway-szolgáltatás a Bridge mellett, NEM a Bridge folyamatában.

  python -m faber_felho fut        a figyelő: a Bridge kérelem-sorából a saját (vagy árnyék-) kérelmét veszi fel
  python -m faber_felho egyszer    egy kör, aztán kilép (próba)
  python -m faber_felho beallit    a Managed Agents ágens és környezet létrehozása (egyszer; az azonosítókat kiírja)

Részek: `futtato` (Managed Agents munkamenet), `homokozo` (az ágens és a környezet leírása, a titok-őr),
`muhely` (a javítás útja: munkamenet → folt → őr → ág → PR → kártya), `bridge_kliens`, `naplo`, `muhelyek`.
"""
