---
name: an-dev-licensing
description: Use before adding, upgrading, vendoring or swapping ANY third-party dependency, model weight, font, art asset or JS bundle in the an repo — and before writing any licence claim into a doc, comment or PR body. Also use when choosing between two libraries that solve the same problem, when a search result recommends the obvious package, and when deciding whether an asset an end user's video will contain may ship. Triggers on "add a dependency", "which library", "vendor", "is X permissive", "can we use", "licence", "license", "attribution", "model weights".
---

# an-dev-licensing — the perimeter

`an` produces artifacts a user ships. That makes it a commercial-adjacent product, and the
licence question is not paperwork: **a licence defect is the only failure that reaches
backwards through completed work.** A video shipped with an unattributed CC BY asset cannot
be un-shipped. Everything else on the roadmap can be fixed forward.

**An unverifiable licence is a refusal, not a warning.**

## Rule 1 — the chip is not evidence, in either direction

Never take a licence from a GitHub repo header, an npm `license` field, a PyPI classifier,
or a summary written by anyone (including a previous agent, including this file). Open the
licence file at **the version you are pinning** and read it. Record the URL you fetched.

From one verification pass across ~60 candidates, three would have been mis-verdicted by
trusting the chip **in both directions**: one shows Apache-2.0 and hides an AGPL subtree;
one shows Apache-2.0 and hides an in-file non-commercial notice; one has no licence file at
all, with the terms living only at a URL. Two more show `NOASSERTION` and are plainly
permissive.

So: `NOASSERTION` is a signal to read the file, and an SPDX chip is *also* a signal to read
the file.

## Rule 2 — code, weights and editor are three separate licences

This is where the traps concentrate, and every one of these is real:

| Shape | Example |
|---|---|
| Permissive package, non-commercial default model | `rembg.remove(img)` with no session silently downloads a CC-BY-NC model. The package is MIT; the model is not. Pin an explicit session, and **assert the pinned name in a test** — a comment will not survive a future agent "fixing" the dependency. |
| Permissive runtime, per-seat obligation on *your users* | Spine's runtimes are free to integrate, but "each user of the Products must obtain their own Spine Editor license". For a library, that liability is transitive. Disqualifying. |
| Permissive runtime, proprietary authoring | Rive's runtime is genuinely MIT; producing `.riv` needs a per-seat SaaS editor. Not a violation — a pipeline commitment. Decide it as one. |
| Permissive wrapper over a copyleft binary | The GPL phonemization cluster: several "MIT" loaders exist whose purpose is to install GPL binaries. Every path terminates at GPL-3.0. |
| Source-available, reads as open | Remotion: employee-count cap on free use, and an explicit prohibition on distributing a derivative renderer — which is what `an`'s backend is. |
| Licence changed since you last looked | GSAP's terms changed in 2025: free for commercial use, but prohibited uses reach visual animation builders. |

## Rule 3 — vendoring is a licensing act

A vendored MIT bundle ships **with its notice**, because MIT requires the copyright line
*and* the permission text "in all copies or substantial portions". A minified banner that
names the licence and links to it discharges **neither** — verified against the vendored
PixiJS bundle, whose banner has no copyright line and no permission text.

The in-repo pattern to copy (`an/stage/runtime/vendor/`):

- bytes taken from the **npm tarball**, not a CDN — identical content, but only the tarball
  carries a registry integrity hash to check *before* unpacking;
- the file kept **byte-identical** to the published release (including its trailing
  `sourceMappingURL` comment — editing it would forfeit the ability to re-check the digest
  against upstream forever);
- both the bundle and its licence **pinned by sha256 in a test**;
- both marked `-text` in `.gitattributes`, or the Windows CI leg CRLF-converts them and the
  digest goes red on that leg only;
- **not** under a path matched by `.gitignore` — `dist/` is ignored here, so a bundle
  vendored there would silently never ship.

## Rule 4 — an asset's licence must reach the artifact

A licence recorded and never displayed is not compliance. CC BY needs attribution *and*, for
a modified work, an indication that changes were made — and `an` genuinely modifies what it
ingests: it wraps an avatar into a rig.

Two live consequences:

- The DiceBear **software** licence (MIT) is a separate fact from each **style** licence.
  DiceBear itself splits them under `# Design` and `# Code` headings inside every per-style
  licence file. Of the 27 styles `an` can request, 11 are CC0, 12 are CC BY 4.0, and the
  Pablo Stanley set carries bespoke "free for personal and commercial use" terms that are
  *not* Creative Commons. See `misc/docs/wave1_verification.md` for the table.
- Default to a CC0 asset where one exists that fits. A default carrying an attribution duty
  makes every user of the default liable for discharging it, whether or not they know.

## Rule 5 — enforce in code, not in prose

Each of the traps above is the *first search result* for a problem `an` is about to have. A
sentence in a doc does not survive an agent reaching for the obvious package at 2am. What
survives:

- a test that asserts the pinned model or session name;
- a test that asserts a vendored file's digest;
- a test that asserts a licence notice is present in the installed package;
- a manifest of every non-`an`-authored byte, with a test that fails when a file appears
  without a row.

## Rule 6 — the perimeter is four *named* licences plus explicit rulings, not a vibe

The roadmap states the perimeter as "MIT / BSD / Apache-2.0 / ISC only". Read literally that
disqualifies permissive licences nobody meant to exclude, so the perimeter is: **those four,
plus anything added here by an explicit, dated ruling that names what was read.** Anything
else is `UNVERIFIABLE` until someone does the reading.

### Rulings on the record

| Licence | Ruled | Why, and what it obliges |
|---|---|---|
| **MIT-CMU** (Pillow) | **INSIDE**, 2026-08-21 | Read at `pillow-11.3.0.dist-info/licenses/LICENSE`; the distribution declares `License-Expression: MIT-CMU`. Grants use, copy, modify and distribute "for any purpose and without fee". **No copyleft, no field-of-use limit, no commercial restriction.** It carries two obligations, both MIT/BSD-shaped: the copyright notice and permission notice must appear in all copies *and in supporting documentation*, and the author's name may not be used in advertising without written permission — i.e. MIT plus BSD-3's no-endorsement clause. `an` takes Pillow as an installed dependency and redistributes none of its bytes, so the notice obligation is discharged by pip; if it is ever vendored, Rule 3 applies. |

**How to add a row here.** Read the licence file at the pinned version, quote the clause that
decides it, name the *shape* it matches (MIT-plus-X, BSD-shaped, …), and state what it
obliges `an` to actually do. A row with no obligation column is a chip with extra steps.

**Note what this rule does not license you to do.** It admits *permissive variants*. It is
not a doorway for weak copyleft, source-available terms, non-commercial clauses, or anything
whose obligations vary by how the artifact is distributed. Those are the shapes Rule 2 is
about, and none of them becomes acceptable by being written into a table.

## Licence classes an asset can be in (an#211)

`an.ir.assets.license_class(source)` is the one classifier `an credits` and the
render-end check read. Five answers, and `unknown` is not `free`:

| Class | Codes (normalised: lowercase words joined by `-`) | Meaning for the video |
|---|---|---|
| `attribution` | `ATTRIBUTION_REQUIRING_LICENSES` (CC BY, BY-SA, BY-ND) | shippable; the credit MUST be displayed |
| `noncommercial` | `NONCOMMERCIAL_LICENSES` (CC BY-NC, BY-NC-SA, BY-NC-ND), the ElevenLabs free plan | shippable in a personal or private video with its credit, **never commercially**: `an credits` lists it under NON-COMMERCIAL USE ONLY and its credit under MUST BE DISPLAYED; publishable, never blocking; `Rights.commercial` / `CreditsReport.commercial` are false; `find(rights="commercial")` leaves it out (an#373) |
| `free` | `cc0-*`, `pd`, `pdm`, `public-domain…`, `cc-pdm…`, `mit…`, `apache…`, `bsd…` | shippable; nothing owed |
| `private` | `all-rights-reserved…`, `private-study…`, `arr` | **not publishable**: all rights reserved, private study only — `an credits` opens with it and `render` ends with a `PrivateStudyWarning` |
| `unknown` | anything else, or none | UNVERIFIED — behaves like a refusal until someone reads the licence |

**Restrictions on top of the class** (an#743): `AssetSource.restrictions` holds `lacing.Restriction` records (`revenue_cap` with `usd`, `territory_excluded` with `codes`, any other kind recorded as given), as `lacing.Rights.restrictions`. The licence still classifies; `an.ir.assets.restriction_breaches(source, use=None)` reads each restriction against a `lacing.Use(revenue_usd=, territory=)` (`None` is an unstated `Use()`) through `lacing.restriction_breach`, failing closed (an unstated revenue or territory, a kind nobody knows, a recorded code nobody can place). `an credits --revenue-usd N --territory US` builds the `Use` (a territory it cannot place exits with an error) and passes it as `credits_for_project(..., use=)` / `CreditsReport.use`; the report lists what it breaks under RESTRICTED (flagged, never blocking) and `CreditsReport.commercial` is false while anything is. `credits_for_scene` states no use, so its `commercial` is false for any asset carrying a restriction. The territory vocabulary (ISO codes, `UK`/`EL` aliases, `WORLD`, the EU's members) is lacing's (`lacing.territory`), never copied here. The library roll-up does not carry restrictions yet (an#744).

**Named licences** (an#756): `an.ir.assets.NAMED_LICENSES` classes a licence document its code names, whatever the provider (foley's `Pixabay-Content`, `procedural-free`, `research-only`, and `Sonniss-GDC-2.0` for a source recorded outside foley, which writes only the unversioned code), matched WHOLE, version included: a code with more words, or an unread version, is not the one that was read. `UNCLASSED_LICENSES` keeps the codes left `unknown` on purpose with their reason, which `an credits` prints (`user-owned`, plain `Sonniss-GDC`, `CC-Sampling+-1.0`, `owned-pack`, `ElevenLabs-SFX`, `RemArc`, `fal-partner-unverified`, `Tencent-Hunyuan-Community`). A new row cites the URL and the date it was read.

Strictness, for every roll-up: `private` > `unknown` > `noncommercial` >
`attribution` > `free`. A licence version at the end of a code counts as its
family (`cc-by-nc-4.0` is `cc-by-nc`'s class). Provider terms (`an.ir.assets.PROVIDER_TERMS`) class what a
provider made for you under its own terms, and their restriction is printed
wherever the asset is listed: ElevenLabs' paid and free plans, and Stable
Audio's `stability-community` (`free`; the licence ends above USD 1M annual
revenue — read at stability.ai/community-license-agreement, 2026-10-06),
and OpenAI's `openai-output-owned` (`attribution`: the credit discloses AI
generation — Terms of Use and Sharing & Publication Policy; OpenAI assigns its
rights "if any", output may not be unique, usage policies apply — read
2026-11-03 through archived copies, an#728; the class is the maintainer's call,
an#742).
`AssetSource.cacheable` is `None` when not recorded; `False` means the terms
forbid keeping the bytes, and the sounds store refuses them (an#332).

`private` exists because end users study real footage: art carved from a film
is legitimately used to learn a style, and must never be shipped. Recording it
honestly (not as a permissive licence nobody granted) is what lets the tool say
so. An environment's planes may each carry their own `source`, so a composite
stage credits every part of it; `credits_for_scene` restricts a render's check
to the assets its shots actually name.

## Per-file and per-part statements never relax; conflicts inform, never block (an#345, an#357)

A library version can state a licence per file (`file_sources`, each source
sha-pinned; `publish(license_parts=…)`, `--license-part`) or per part (an
`Attachment.source` pinned to its file's digest). The rule any change to that
code must keep, enforced in `an.library.api._PerFileRule`:

- **What binds a file's bytes is the strictest of** its per-file statement, its
  per-part source, the same bytes at another path, and everything the asset's
  own chain (`previous`, back to the first) or a `derived_from` parent said
  about those bytes. A freer statement is **kept, never discarded**, and
  recorded as a `RightsConflict` (on the floor statement under `conflicts`, in
  `PublishResult.conflicts`, in a check-out's origin block), shown by `an
  credits`, `an library show`, `an library sheet` and `an validate` as a
  warning (the maintainer's decision on an#357, 2026-10-09: inform, don't
  block). `--strict-assets` is the opt-in that refuses: `publish`/`promote`
  (`strict_assets=True`, only when a version is written), `an validate`
  (an error) and `an render` (refused). Three refinements from the review
  round: an explicit claim answers SILENCE (a lineage `unknown` does not bind
  it, as a pinned per-part source always labelled an unlabelled file); through
  `previous` only statements about these very bytes bind (a hat added in v002
  is nobody's earlier bytes), while through `derived_from` a parent's own
  label binds new bytes too (probe T4, a re-carve); and a per-part stamp the
  character factory's record confirms (`factory_drew`) speaks for its bytes
  alone (an#281). A relicence resolves
  a conflict deliberately — and it lists the digests it `covers`; a
  per-file statement stricter than it keeps binding, and bytes the lineage
  labelled stricter per file and not labelled again by the relicensing publish
  (moved to another path, or re-added later) stay out of `covers`, so a
  relicence never frees a private part it did not name; nor a per-part source
  of its own version stricter than it.
- **A version's rights include what the rule states about its own bytes**
  (`_rule_contributions`), and so do the rights of anything derived from a
  relicensed version: the rights walk stops at a relicence, the rule does not
  for bytes it did not cover, and the two must never disagree (an#357 review
  finding 1: otherwise a derivative of a relicence that left a private head
  uncovered read free).
- **Per-file statements count toward a version's rights, never toward the label
  of the files nothing itemises** (`version_sources(per_file=False)`, at every
  depth): otherwise one private head re-spreads "private" over every file of
  every derivative, which is the bug that motivated them.
- Same bytes at two paths: the strictest statement, never the last path's.
- A statement speaks only for its digest: an edited file loses it and is
  recorded `unlabelled` (never re-pinned by path).
- Before changing what a statement says, run `reindex_changes(library)` (`an
  library reindex --dry-run`) on the real libraries and list what moves.

The negative tests replay the red-team probe's five relaxations, per file
(`tests/test_library_file_sources.py`) and per part
(`tests/test_library_rights_conflicts.py`). A change that makes one of them
pass by relaxing is a licence defect, not a refactor; one that makes a
conflict refuse by default reverses the maintainer's decision.

## When you cannot verify

Say so, in the artifact. `UNVERIFIABLE` is a real verdict and it behaves like
`DISQUALIFIED` until someone does the reading. Do not launder a second-hand claim into a
first-hand one by restating it without its source — that is how "X is MIT" becomes true by
repetition.

## Where the answers already are

`misc/docs/wave1_verification.md` holds the verified DiceBear table and the vendored-engine
provenance. The epic (#9) carries the federation-wide excluded/substitute table. Both cite
URLs; extend them rather than re-deriving.
