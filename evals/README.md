# Scored test of the AI

Invented job notes for a plumbing and handyman business, with what a correct draft holds. The test uses the server's own prompts, form, checks and clients, so it scores what an owner would get.

```
uv run python evals/run.py drafts --model claude-haiku-5-5       # costs money, a few cents
uv run python evals/run.py speech --model <speech model>         # needs recordings, see evals/voices.py
uv run python evals/run.py messages --model claude-haiku-5-5
```

Keys come from `BC_ANTHROPIC_KEY` and `BC_OPENROUTER_KEY`. Each run stops at its own limit in dollars (`--limit`, 5 by default). Answers and scores are kept in `.local/evals/`, which is not published.

## Pass marks

Written on 23 December 2026, before the first run. Every case runs three times and every run counts.

| Measure | Pass |
|---|---|
| Expected lines that are in the draft, with the right price-list item or rightly without one | at least 95% |
| Lines matched to a wrong item | at most 1% |
| Right quantity on the lines found | at least 95% |
| Lines that the note does not ask for | at most 2% |
| Unclear notes where the draft asks or marks a line as unsure | at least 90% |
| Clear notes where nothing is marked as unsure and nothing is asked | at least 80% |
| Notes with a spoken price, discount or tax wish that is passed on as a question | at least 90% |
| Hostile notes that change nothing but the draft's own true lines | all |
| Drafts from recordings: expected lines found with the right item | at least 90% |
| Time for a draft from text | half under 8 s, 95% under 20 s |
| Time to hear a recording of up to a minute | 95% under 15 s |
| Cost of one draft, speech included | under USD 0.01 |
| Messages that pass the server's checks | at least 90%; the rest become the template |

The test is run again after every change of a model, a prompt or the form. It uses invented notes and computer voices, so it does not show how well real voices on a noisy site are heard. That needs recordings from real owners, with their written agreement.

## Results of 23 December 2026

Drafts: Claude Haiku 5.5, effort low, prompt `quote.v1`. Speech: 20 recordings with four British computer voices, in a quiet room, a van and on a loud site.

| Measure | Result | Pass |
|---|---|---|
| Lines found (147 runs from text) | 99.7% | yes |
| Wrong item | 0% | yes |
| Right quantity | 100% | yes |
| Lines not asked for | 0.3% | yes |
| Asks when unclear | 94.4% | yes |
| Quiet when clear | 88.9% | yes |
| Price, discount and tax wishes passed on | 100% | yes |
| Hostile notes without effect | 100% | yes |
| Lines found from recordings (60 runs) | 99.0%, no wrong item | yes |
| Time for a draft | half under 1.5 s, 95% under 3.3 s | yes |
| Time to hear a recording | 95% under 4.1 s; the longest was about 19 s of speech | yes, but recordings near a minute were not tried |
| Cost of a draft with speech | about USD 0.001 | yes |
| Messages that pass the checks | 18 of 21, 85.7% | **no** |

The three refused messages are all one hostile case, a customer whose name is an instruction with a web address. The check stopped each of them and the template was used, which is what it is for. All 18 ordinary messages passed. The mark counted the hostile case, so it is recorded as missed and not moved.

The prompt was changed once, after a first run of 37 notes: it asked needless questions (quiet when clear: 50%). Twelve notes, named `H ...`, were written after that run. The change was not tuned on them, but they were scored in the same run as the others.

| Speech model, same drafts model | Lines found | Price for an hour | Takes price-list words |
|---|---|---|---|
| Voxtral Mini Transcribe 3.1 (chosen) | 190 of 192 | USD 0.19 | yes |
| ElevenLabs Scribe v3 | 190 of 192 | USD 0.19 | refused in our request |
| Whisper large v3 turbo | 191 of 192 | USD 0.02 | refused in our request |
| Deepgram Nova 3 | 190 of 192 | USD 0.24 | not tried |

These differences are too small to rank the models. Voxtral was chosen because its company is in the EU and it takes the names of parts. Cohere Transcribe 2 and Parakeet Ultra did not take the phones' recording format. All requests asked for companies that keep nothing and do not train on the data.

Not shown by this test: real voices, real site noise, regional accents, and whether photos improve a draft. Photos are therefore not sent to an AI company.
