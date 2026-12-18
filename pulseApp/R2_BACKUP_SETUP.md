# Persistent SQLite backups on Render Free with Cloudflare R2

PulseFeed continues to use its existing local SQLite database. When the R2
environment variables are present, the app restores the latest snapshot if the
local database file is missing, uploads a snapshot at startup, and then uploads
one every five minutes. A final snapshot is attempted during graceful shutdown.

## Cloudflare setup

1. In Cloudflare, open **Storage & databases → R2** and complete the R2
   subscription checkout.
2. Create a bucket using the **Standard** storage class. Do not use Infrequent
   Access for this backup.
3. Create an R2 S3 API token with **Object Read & Write** permission, restricted
   to the new bucket.
4. Copy the Account ID, Access Key ID, and Secret Access Key. The secret is
   shown only once.

## Render environment variables

Add these variables to the existing `pulsefeed` web service. Do not remove
existing variables.

| Variable | Value |
| --- | --- |
| `R2_ACCOUNT_ID` | Cloudflare Account ID |
| `R2_ACCESS_KEY_ID` | R2 Access Key ID |
| `R2_SECRET_ACCESS_KEY` | R2 Secret Access Key |
| `R2_BUCKET` | Exact bucket name |
| `R2_OBJECT_KEY` | `backups/pulsefeed.sqlite3` |
| `R2_BACKUP_INTERVAL_S` | `300` |

The object key and interval are optional; the values above are their defaults.
Never commit these credentials to Git or send them in chat.

## Recovery behavior

- If a non-empty local database exists, it is retained and becomes the next
  snapshot source.
- If the local database is missing, the app downloads the R2 snapshot and runs
  SQLite `quick_check` before replacing the local file.
- If a remote snapshot exists but cannot be downloaded or validated, startup
  fails rather than silently starting with an empty database.
- Snapshot upload errors are logged and retried at the next interval.
- With a five-minute interval, an abrupt crash can lose up to roughly five
  minutes of changes that have not yet reached R2.

## Free-tier limits and billing

Cloudflare R2 Standard currently includes 10 GB-month of storage, 1 million
Class A operations, 10 million Class B operations, and free egress each month.
One upload every five minutes is about 8,640 uploads in a 30-day month, well
below the Class A allowance for this single snapshot object.

R2 setup includes a subscription checkout and Cloudflare may require a payment
method. Usage beyond the included free allowance is billable. Monitor usage in
Cloudflare Billing; this is a free-tier configuration, not a guarantee that
Cloudflare can never charge for overages.

This feature only protects data collected after the remote snapshot is first
created. It cannot reconstruct historical records already lost before setup.
