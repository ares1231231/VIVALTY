# International property aggregation

## Active initial source
Gatehouse International Mediação Imobiliária Lda, Portugal. Its published
[content licence](https://algarveprop.com/content-licensing-attribution/)
permits commercial use of listing data under CC BY-SA 4.0. The 23 records in
`data/gatehouse_algarve_2026-12-30.json` are dated catalogue observations,
not live availability checks. Each source URL comes from the agency's catalogue.
Images may carry separate rights and are not imported. No booking or sale
enquiries are accepted for external records. Vivalty visibly links to the
original provider, credits it and labels adaptations.

The initial snapshot is loaded idempotently at app startup. It is never treated
as an up-to-date feed: after 45 days without a fresh observation, its records are
archived at startup or during the weekly owner job. Do not arbitrarily update
observation dates; check the source and its terms.

## Add open-licensed providers in any country
Create a reviewed JSON snapshot in the same schema. The importer validates
countries/currencies, dates, positive prices and areas, URLs and the supported
licence. It deduplicates by provider and original URL, records price changes
on newer observations, and can archive missing listings for a complete source
snapshot only. Run:

    python manage.py import_open_catalog path/to/snapshot.json
    python manage.py import_open_catalog path/to/snapshot.json --apply --authorized

Only CC BY-SA 4.0 is currently supported by this importer. Do not use the open
catalogue importer for restricted commercial API data.

## Agency syndication: Spain, France, Italy and beyond
Existing verified agency accounts can supply authorized JSON or a Kyero-style
XML sale feed (not a download from Kyero's consumer portal). The XML subset
requires a per-property original URL, authorized images, price, currency, town,
type, sale frequency and a description. New listings go to moderation.

    python manage.py import_partner_listings feed.xml --format kyero --country ES --agency agency@example.com
    python manage.py import_partner_listings feed.xml --format kyero --country FR --agency agency@example.com --authorized --apply

Use --archive-missing only for the agency's complete authoritative feed.
For other file formats adapt to the existing JSON contract. Do not use another
portal's data or photos without permission.

## Potential sources requiring additional authorization
- Spain, Portugal, Italy: [idealista Search API](https://developers.idealista.com/access-request?action=main).
- Spain/France: [Lystos API](https://www.lystos.com/api) — obtain public
  redistribution permission and price quote.
- France: [Regroupe Immo API](https://regroupe-immo.fr/conditions-api) —
  written agreement needed for Vivalty's use as an aggregator; terms impose
  noindex and restrictions on onward data distribution. Requires a separate,
  restricted adapter and contractual approval; do not mix with the open feed.
- Agency direct XML: [Kyero feed specification](https://help.kyero.com/estate-agents/xml-import-specification);
  agency supplies its own inventory and confirms rights. No paid API account
  has been created and no subscription has been purchased.

## Remaining work
The open snapshot is not a recurring crawl. Obtain an authorized renewable
agency feed to keep it current; obtain authorized source access in Spain and
France. Deduplication currently covers identical source URLs or agency IDs,
not fuzzy cross-source identification of the same physical property. Test any
new provider with a small dry-run and review before publishing.
