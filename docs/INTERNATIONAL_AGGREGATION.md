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

## PropertyList Spain pilot (not enabled by default)

[Portal signup](https://partners.propertylist.es/signup), [agreement](https://partners.propertylist.es/agreement),
and [feed documentation](https://docs.propertylist.es/partner-feed).
The importer and HTML catalogue are separate from general Property data, REST
APIs, statistics, AI and investment scoring. Only Spanish sale listings are
included initially. All enquiries use the tagged PropertyList hosted form;
no direct agency contact data is collected. Display agency name, listing
reference, supplied card/detail logo, ordered photos, original descriptions and
notice about sharing enquiries. No photo export or bulk API.

Validate the provider's synthetic sample without writes:

    python manage.py sync_propertylist --sample /path/to/propertylist_v1.json

Only after PropertyList approves the company and Vivalty portal, and the
operator has verified the actual feed, add secret environment variables
`PROPERTYLIST_FEED_URL` (private JSON feed URL), `PROPERTYLIST_PORTAL_TAG` (assigned
tag) and `PROPERTYLIST_APPROVED=1`. First run `python manage.py sync_propertylist`
to dry-run the complete snapshot, then `python manage.py sync_propertylist --apply`.
Never commit the feed URL, sample or actual catalogue. Run the apply command
at least every six hours via a dedicated scheduled worker; run
`python manage.py sync_propertylist --purge-stale` daily. Set alerts on job
failures, contact PropertyList if fetches fail for 48 hours, and disable the
portal integration if approval is withdrawn. Missing records are deleted
atomically after a valid complete feed; older, partial or invalid feeds are
rejected. Pages fail closed 24 hours after last successful sync. On termination,
remove all records and credentials. Update privacy information and review
anti-scraping measures with the approved provider before production activation.
The portal is linked from the Spanish marketplace only after a valid live sync.
Do not deploy with approval flag enabled until all obligations are satisfied.
