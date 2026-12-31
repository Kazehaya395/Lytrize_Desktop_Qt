# Lytrize Cloud Data Warehouse User Guide (v2.0.0)

This guide walks through connecting Lytrize Desktop (Windows and Linux) to cloud data warehouses, loading tables or custom **LyQL** queries, refreshing saved dashboards and resolving the real-world quirks each warehouse introduces.

Lytrize keeps base installers lightweight by shipping cloud warehouse drivers as **one-click optional add-ons** powered by official Apache-2.0 Python drivers and Apache Arrow streaming.

## 1. Supported Cloud Data Warehouses

| Warehouse | Connector Name in Lytrize | Driver Add-On | Approximate Size | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Databricks SQL Warehouse** | `Databricks SQL Warehouse` | `databricks-sql-connector`, `pyarrow` | ~85 MB | Verified |
| **Snowflake Data Cloud** | `Snowflake Data Cloud` | `snowflake-connector-python`, `pyarrow` | ~90 MB | Verified |
| **Google BigQuery** | `Google BigQuery` | `google-cloud-bigquery`, `pyarrow` | ~65 MB | Verified |

Future cloud data warehouses (such as Amazon Redshift, ClickHouse or Trino) will be added as dedicated sections in this guide as each connector is verified.

## 2. Shared Setup & Workflow (All Cloud Warehouses)

### 2.1 Installing a Warehouse Add-On (One Click)
1. Open **Data Studio** and click **Database** in the top toolbar.
2. In the **Connector** dropdown, choose your cloud warehouse (for example, `Databricks SQL Warehouse`, `Snowflake Data Cloud` or `Google BigQuery`).
3. If the driver is not installed yet, click **Install Add-On** in the top status bar of the dialog.
4. Lytrize downloads the official driver into an isolated per-addon folder inside your local Lytrize directory (`addons/<warehouse>/`) without modifying system Python or OS keyrings. Once installed, the status bar shows `reader available: ...`.

### 2.2 Saving & Reusing Connection Profiles
- After filling in your connection fields, click **Save** next to the **Saved** dropdown so you can reuse the connection later in Data Studio or Vault & Sync.
- **Privacy & Security:** Passwords, access tokens and key paths are never written to `lytrize.db` or `.lybackup` Session Packages, and all secrets are automatically redacted from error banners and logs. Saved credentials stay in Lytrize's local encrypted store on your device with zero OS keyring dependency.

### 2.3 Browsing, Previewing & Loading Data
- **Test connection:** Runs a lightweight `SELECT 1` check (or validates your selected table/query with `LIMIT 1`).
- **Browse tables:** Discovers accessible tables and views in a single warehouse session. Use the filter box to search, click any item to populate the table field or double-click to load it.
- **Copy name / Query in LyQL:** Copy the exact 3-part qualified table name or switch directly into **LyQL (SQL query)** mode with a starter `SELECT` query prefilled.
- **Preview (20 rows):** Inspects the first 20 rows inline inside the dialog before ingesting the full table.
- **Row limit:** Defaults to `500,000` rows to prevent accidental multi-million-row pulls. Set **Row limit** to `0` for no limit (full table ingestion).
- **Edit Query:** After loading a warehouse table or LyQL query into Data Studio, use **Edit Query** in the Data Studio toolbar to reopen the Database dialog prefilled with your active connector and query.
- **Combining Across Warehouses & Files (`Unify`):** Open **Data Studio -> Unify** and click **Database** alongside **Local Files** and **Cloud Files** to **Append Rows (Union)**, **Merge Columns (Join)** or build a **Relationship Model (Star Schema)** combining tables from Databricks, Snowflake, BigQuery, local databases and local or cloud files.

## 3. Databricks SQL Warehouse

### 3.1 Prerequisites in Databricks
Before connecting from Lytrize, make sure you have:
1. An active **Databricks SQL Warehouse** (Serverless, Pro or Classic) with `CAN USE` permission.
2. `USE CATALOG`, `USE SCHEMA` and `SELECT` privileges on the Unity Catalog tables or views you want to query.
3. A **Personal Access Token (PAT)** for your Databricks user account.

### 3.2 Step 1: Gather Connection Details in Databricks
1. **Find Server Hostname and HTTP Path:**
   - Open your Databricks workspace in a browser.
   - In the left sidebar, go to **SQL Warehouses** and click the warehouse you want to use.
   - Open the **Connection details** tab.
   - Copy **Server hostname** (example: `dbc-12345678-9abc.cloud.databricks.com`).
   - Copy **HTTP path** (example: `/sql/1.0/warehouses/0123456789abcdef`).
2. **Generate a Personal Access Token (PAT):**
   - Click your user profile icon in the top-right corner of Databricks and open **Settings**.
   - Go to **Developer** -> **Access tokens** -> **Manage** -> **Generate new token**.
   - Enter a comment (for example, `Lytrize Desktop`), set a lifetime in days and click **Generate**.
   - Copy the token immediately (it starts with `dapi...`) because Databricks will not show it again.

### 3.3 Step 2: Configure the Connection in Lytrize
1. Open **Data Studio -> Database**.
2. Set **Connector** to **`Databricks SQL Warehouse`** and click **Install Add-On** if prompted.
3. Keep **Connection fields** selected and fill in:

| Lytrize Field | Required? | What to Enter | Example |
| :--- | :--- | :--- | :--- |
| **Server Hostname** | Yes | Hostname from Connection details (`https://` is stripped automatically if pasted) | `dbc-12345678-9abc.cloud.databricks.com` |
| **Password / Token** | Yes | Your Databricks Personal Access Token (`dapi...`) | `dapi1234...` |
| **HTTP Path** | Yes | HTTP path from Connection details | `/sql/1.0/warehouses/0123456789abcdef` |
| **Catalog** | Optional | Unity Catalog name. Leave blank to browse all accessible catalogs | `main` or blank |
| **Schema** | Optional | Schema name. Leave blank to browse all accessible schemas | `analytics` or blank |

4. *(Alternative)* If you prefer **Connection URI** mode, use:
   ```text
   databricks://token:<PAT>@<server_hostname>?http_path=/sql/1.0/warehouses/<warehouse_id>&catalog=<optional>&schema=<optional>
   ```
5. Click **Save** to store the profile, then click **Test connection**.

### 3.4 Step 3: Browse, Preview & Load
1. Click **Browse tables**. When **Catalog** and **Schema** are left blank, Lytrize runs a single-query Unity Catalog lookup against `system.information_schema.tables` (falling back to `SHOW CATALOGS` / `SHOW SCHEMAS` / `SHOW TABLES` on the same session if needed) and lists full 3-part names (`catalog.schema.table`).
2. Select a table and click **Preview (20 rows)** to verify columns and values.
3. Set **Row limit** (`0` for the full table, or keep `500,000` for large tables) and click **Load into Lytrize**.

### 3.5 Databricks Quirks, Issues & Workarounds

- **Warehouse cold-start delay (30 to 120 seconds):**
  - *Symptom:* The first `Test connection` or `Browse tables` call hangs for a minute or times out.
  - *Cause:* Stopped Classic or Pro SQL Warehouses take time to spin up compute clusters on first request.
  - *Workaround:* Start the warehouse in Databricks **SQL Warehouses** first (or switch to a Serverless SQL Warehouse for fast cold starts), then retry in Lytrize.

- **Spark SQL backtick quoting in LyQL:**
  - *Symptom:* A custom **LyQL (SQL query)** fails with a syntax error when table or column names are wrapped in double quotes (`"my_table"`).
  - *Cause:* Databricks Spark SQL quotes identifiers with backticks (`` ` ``), not ANSI double quotes (`"`).
  - *Workaround:* Lytrize automatically backtick-quotes direct **Table** selections (for example, `` `catalog`.`schema`.`table` ``). When writing custom **LyQL (SQL query)** SQL, use backticks around identifiers with spaces or special characters.

- **Missing 3-part table qualification:**
  - *Symptom:* `TABLE_OR_VIEW_NOT_FOUND` when typing a bare table name while **Catalog** and **Schema** are blank.
  - *Workaround:* Click **Browse tables** and pick the table from the list so Lytrize inserts the full `catalog.schema.table` identifier, or fill in **Catalog** and **Schema** in the connection form.

- **Empty table list or `PERMISSION_DENIED`:**
  - *Cause:* The token's user lacks Unity Catalog grants or workspace `CAN USE` permission on the SQL Warehouse.
  - *Workaround:* Ask a workspace admin to grant `CAN USE` on the SQL Warehouse plus `USE CATALOG`, `USE SCHEMA` and `SELECT` on the target tables.

- **`401 Unauthorized` / `Invalid access token`:**
  - *Cause:* The PAT expired, was revoked or had extra leading/trailing spaces when pasted.
  - *Workaround:* Generate a fresh PAT in Databricks **Settings -> Developer -> Access tokens**, paste it cleanly into the token field and click **Save** to update your saved profile.

## 4. Snowflake Data Cloud

Snowflake has several account-identifier, authentication and network-policy rules that commonly trip up desktop BI clients. Follow the steps below carefully to avoid the most frequent roadblocks.

### 4.1 Prerequisites in Snowflake
1. A Snowflake account with at least one accessible virtual **Warehouse** (such as `COMPUTE_WH`).
2. A **Role** with `USAGE` on the warehouse, database and schema plus `SELECT` on the target tables or views.
3. Valid authentication credentials (Snowflake password, corporate SAML 2.0 SSO or a **Programmatic Access Token (PAT)**).

### 4.2 Step 1: Copy Exact Values from Snowsight Account Details
1. Sign in to **Snowsight** (the Snowflake web UI).
2. Click your account/profile menu in the **bottom-left corner** -> **Account** -> **View account details**.
3. Copy these exact values:
   - **Account identifier:** Use the full **`ORGNAME-ACCOUNTNAME`** string (example: `ORGNAME-ACCT123`), or copy the full **Account/Server URL** (`ORGNAME-ACCT123.snowflakecomputing.com`). Lytrize strips `https://` and `.snowflakecomputing.com` automatically.
     - **Important:** Do **not** enter only the short Account name (like `ACCT123`) without the `ORGNAME-` prefix, or Snowflake will reject the connection with HTTP 404.
   - **Login name:** Copy the exact **Login name** shown in Account Details (on trial and Google/Microsoft sign-in accounts, this is usually your email address in uppercase, such as `YOU@GMAIL.COM`). Do **not** use your display name.
4. Note your **Warehouse** name (shown in the top-right of worksheets, commonly `COMPUTE_WH`) and your **Role** (for example, `ACCOUNTADMIN` or `ANALYST`).

### 4.3 Step 2: Pick the Right Authentication Method (Read Carefully)

Snowflake behaves very differently depending on how you sign in to Snowsight:

#### Option A: Standard Snowflake Username & Password
- Enter your **Login name** and **Password**.
- Leave **Auth mode** blank.

#### Option B: Corporate SAML 2.0 SSO (Okta, Microsoft Entra ID / Azure AD, Ping, ADFS)
- Enter your **Login name**.
- Leave **Password** blank (Lytrize automatically sets `authenticator=externalbrowser` when both Password and Auth mode are blank, or you can type `externalbrowser` in **Auth mode**).
- Clicking **Test connection** opens your default web browser to finish SSO sign-in.

#### Option C: Personal or Trial Account ("Sign in with Google" or "Sign in with Microsoft")
> **Critical Snowflake Quirk:** Personal and trial accounts that sign in via Google or Microsoft do **not** have a corporate SAML 2.0 Identity Provider configured. Leaving Password blank triggers `externalbrowser`, which Snowflake rejects with error **`250001 / 390190: External browser SSO failed`**.

Use a **Programmatic Access Token (PAT)** instead:
1. **Generate a PAT in Snowsight:**
   - Open **User menu (bottom-left) -> Settings -> Authentication** (or **Admin -> Users & Roles -> click your user -> Programmatic access tokens**).
   - Click **Generate new token**, pick a role (or all roles) and an expiration period, then click **Generate**.
   - Copy the token immediately (Snowflake displays it only once).
2. **Ensure a Network Policy Is Active (Required by Snowflake for PATs):**
   - Snowflake refuses PAT logins with **`390432: Network policy is required`** unless an active network policy covers your account or user.
   - Open a SQL worksheet in Snowsight, paste the following three statements, **select all three lines (`Ctrl+A`)** and click the dropdown arrow next to the Play button -> **Run All**:
     ```sql
     USE ROLE ACCOUNTADMIN;
     CREATE NETWORK POLICY IF NOT EXISTS allow_dev
       ALLOWED_IP_LIST = ('0.0.0.0/0');
     ALTER ACCOUNT SET NETWORK_POLICY = allow_dev;
     ```
   - **Security note:** `'0.0.0.0/0'` is convenient for personal/trial testing from dynamic home IPs. For production or company accounts, replace `'0.0.0.0/0'` with your specific static IP or corporate CIDR range (for example, `'203.0.113.10/32'`).
3. **Paste the PAT into Lytrize:**
   - Paste the PAT into Lytrize's **Password** field.
   - Leave **Auth mode** blank.

### 4.4 Step 3: Configure the Connection in Lytrize
1. Open **Data Studio -> Database**.
2. Set **Connector** to **`Snowflake Data Cloud`** and click **Install Add-On** if prompted.
3. Keep **Connection fields** selected and fill in:

| Lytrize Field | Required? | What to Enter | Example |
| :--- | :--- | :--- | :--- |
| **Account identifier** | Yes | Full `ORGNAME-ACCOUNTNAME` (or Account/Server URL) | `ORGNAME-ACCT123` |
| **Database** | Optional | Database name. Leave blank to browse all accessible databases | `MY_ANALYTICS_DB` or blank |
| **Login name** | Yes | Exact **Login name** from Snowsight Account Details | `YOU@GMAIL.COM` |
| **Password** | Depends | Snowflake password or PAT. Leave blank only for corporate SAML `externalbrowser` | *(token or password)* |
| **Warehouse** | Recommended | Virtual warehouse name (required if your user has no default warehouse) | `COMPUTE_WH` |
| **Schema** | Optional | Schema name. Leave blank to browse all accessible schemas | `PUBLIC` or blank |
| **Role** | Optional | Role to activate for the session | `ANALYST` or `ACCOUNTADMIN` |
| **Auth mode** | Optional | Leave blank for password/PAT or auto-SSO; set `externalbrowser` or `snowflake` explicitly if needed | *(blank)* |

4. *(Alternative)* In **Connection URI** mode:
   ```text
   snowflake://<login_name>:<password_or_pat>@<ORGNAME-ACCOUNTNAME>/<optional_database>?warehouse=COMPUTE_WH&schema=PUBLIC&role=ANALYST
   ```
   *(If your login name contains `@`, URL-encode it as `%40` when typing a manual URI; **Connection fields** mode handles encoding automatically.)*
5. Click **Save** to store the profile, then click **Test connection**.

### 4.5 Step 4: Browse, Preview & Load
1. Click **Browse tables**. Lytrize discovers tables and views in a single Snowflake session (`SHOW TABLES` and `SHOW VIEWS` `IN ACCOUNT` / `IN DATABASE` / `IN SCHEMA`) and displays full 3-part names (`DATABASE.SCHEMA.TABLE`).
2. Select a table (for example, `MY_DB.PUBLIC.SALES_DATA`) and click **Preview (20 rows)**.
3. Set **Row limit** (`0` for the full table) and click **Load into Lytrize**.

### 4.6 Snowflake Quirks, Issues & Workarounds

- **`HTTP 404 Not Found` (or HTML error page):**
  - *Cause:* Only the short Account name (e.g. `ACCT123`) was entered instead of the full `ORGNAME-ACCOUNTNAME` (e.g. `ORGNAME-ACCT123`).
  - *Workaround:* Copy the full **Account identifier** or **Account/Server URL** from Snowsight **Account -> View account details**.

- **`250001 / 390190: External browser SSO failed`:**
  - *Cause:* You left **Password** blank on a personal/trial account that uses Google or Microsoft sign-in without a SAML 2.0 Identity Provider.
  - *Workaround:* Generate a **Programmatic Access Token (PAT)** in Snowsight (Section 4.3 Option C), configure an account network policy and paste the PAT into the **Password** field.

- **`390100: Incorrect username or password was specified`:**
  - *Cause:* Display name used instead of **Login name**, wrong password/PAT or Google-SSO account without a Snowflake password.
  - *Workaround:* Verify **Login name** under Snowsight Account Details and authenticate with a PAT (or valid Snowflake password).

- **`390432: Network policy is required`:**
  - *Cause:* Snowflake requires an active network policy before accepting PAT authentication.
  - *Workaround:* Run the `ACCOUNTADMIN` network-policy SQL in Section 4.3 Option C.

- **Snowsight worksheet error: `Network policy ALLOW_DEV does not exist or not authorized` or `User "..." does not exist or not authorized`:**
  - *Cause:* Two common Snowsight UI quirks:
    1. A newly opened worksheet often defaults to the `USERADMIN` role rather than `ACCOUNTADMIN`.
    2. Clicking the Snowsight **Play** button executes **only the single line where your cursor is placed**, skipping `USE ROLE ACCOUNTADMIN;` and `CREATE NETWORK POLICY`.
  - *Workaround:* Select all lines (`Ctrl+A`) or click the dropdown arrow beside Play and choose **Run All**, or switch the worksheet role selector at the top of the editor to `ACCOUNTADMIN` first.

- **`002003 (42S02): Object '...' does not exist or not authorized`:**
  - *Cause:* Either the table was entered as a bare name while **Database** was left blank, the active **Role** lacks `SELECT` privileges or a custom LyQL query double-quoted a lowercase name when Snowflake stored the object in uppercase.
  - *Workaround:* Always pick tables from **Browse tables** so Lytrize uses the full 3-part `DATABASE.SCHEMA.TABLE` identifier. For direct **Table** mode, Lytrize automatically retries lowercase names in uppercase; in custom **LyQL (SQL query)** mode, write unquoted identifiers or match Snowflake's uppercase names.

- **`No active warehouse selected in the current session`:**
  - *Cause:* **Warehouse** was left blank and the Snowflake user has no `DEFAULT_WAREHOUSE` set.
  - *Workaround:* Enter your warehouse name (for example, `COMPUTE_WH`) in the **Warehouse** field and re-save the profile.

- **Clipped error message in the dialog:**
  - *Tip:* Long warehouse error messages are truncated inline to keep the dialog compact. Hover your mouse over the red status text to read the complete error message in a tooltip.

## 5. Google BigQuery

Google BigQuery uses Google Cloud IAM authentication (either a **Service Account JSON key** or local **`gcloud` Application Default Credentials**) rather than a username and password.

### 5.1 Prerequisites in Google Cloud
1. A Google Cloud project with **BigQuery** datasets/tables (works with both paid GCP projects and the free BigQuery Sandbox).
2. Your exact **Project ID** (found in the GCP Console top project selector under the **ID** column, for example `my-gcp-project-123` rather than the display name).
3. Either a **Service Account JSON key** with BigQuery read/query roles or the `gcloud` CLI authenticated locally.

### 5.2 Step 1: Set Up Authentication in Google Cloud

#### Option A: Service Account JSON Key (Recommended, No CLI Required)
This works identically on Windows and Linux and does not expire.
1. Open **Google Cloud Console** and select your target project in the top bar.
2. In the left navigation menu (or top search bar), go to **IAM & Admin -> Service Accounts**.
3. Click **+ Create service account**, enter a name (for example, `lytrize-reader`) and click **Create and continue**.
4. Under **Grant this service account access to project**, assign both of these roles:
   - **BigQuery Data Viewer** (`roles/bigquery.dataViewer`) to browse datasets and read table data.
   - **BigQuery Job User** (`roles/bigquery.jobUser`) to run `Test connection`, `Preview (20 rows)` and `LyQL` queries.
5. Click **Continue**, then **Done**.
   - *(If you skipped Step 4 during creation: open the service account's **Details** tab, copy its **Email**, click **IAM** in the left sidebar -> **Grant access**, paste the email into **New principals** and add **BigQuery Data Viewer** and **BigQuery Job User**.)*
6. Open your new service account -> click the **`Keys`** tab at the top (next to `Details` and `Permissions`).
7. Click **Add key -> Create new key -> JSON -> Create**.
8. Save the downloaded `.json` key file in a safe local folder (for example, `~/keys/lytrize-bq.json` on Linux or `%USERPROFILE%\keys\lytrize-bq.json` on Windows) and never commit it to git.

#### Option B: `gcloud` Application Default Credentials (No Key File Needed)
If you already use the Google Cloud CLI (`gcloud`) or your organization disables Service Account key downloads:
```bash
gcloud auth application-default login
gcloud auth application-default set-quota-project <your-project-id>
```
Complete the browser sign-in, then leave **Service Account JSON** blank in Lytrize.

### 5.3 Step 2: Configure the Connection in Lytrize
1. Open **Data Studio -> Database**.
2. Set **Connector** to **`Google BigQuery`** and click **Install Add-On** if prompted (`google-cloud-bigquery` + `pyarrow`, ~65 MB).
3. Keep **Connection fields** selected and fill in:

| Lytrize Field | Required? | What to Enter | Example |
| :--- | :--- | :--- | :--- |
| **Project ID** | Recommended | GCP Project ID (optional if already inside your Service Account JSON key) | `my-gcp-project-123` |
| **Service Account JSON** | Optional* | Click **Browse…** and pick your `.json` key file (*leave blank only if using `gcloud` ADC) | `/home/user/keys/lytrize-bq.json` |
| **Dataset** | Optional | Specific BigQuery dataset name. Leave blank to browse all datasets | `sales_analytics` or blank |
| **Location** | Optional | Dataset region/multi-region (leave blank to auto-detect) | `US`, `EU` or `asia-south1` |

4. *(Alternative)* In **Connection URI** mode:
   ```text
   bigquery://<project_id>/<optional_dataset>?credentials_path=/path/to/key.json&location=US
   ```
5. Click **Save** to store the profile, then click **Test connection**.

### 5.4 Step 3: Browse, Preview & Load
1. Click **Browse tables**. Lytrize queries BigQuery's **free metadata API** (`list_datasets` and `list_tables`) using a single client (zero bytes billed) and lists full 3-part names (`project.dataset.table`).
2. Select a table (for example, `my-gcp-project-123.sales_analytics.orders`) and click **Preview (20 rows)**.
3. Set **Row limit** (`0` for the full table, or keep `500,000`) and click **Load into Lytrize**.

### 5.5 BigQuery Quirks, Issues & Workarounds

- **`Your default credentials were not found`:**
  - *Cause:* **Service Account JSON** was left blank and `gcloud auth application-default login` has not been run on your machine.
  - *Workaround:* Click **Browse…** next to **Service Account JSON** and select a downloaded Service Account `.json` key (Option A), or run `gcloud auth application-default login` in a terminal (Option B).

- **`403 Access Denied: User does not have bigquery.jobs.create permission`:**
  - *Cause:* The service account has **BigQuery Data Viewer** (so `Browse tables` works) but is missing **BigQuery Job User** (needed to run `SELECT` queries for `Test connection`, `Preview` and `Load`).
  - *Workaround:* In GCP Console **IAM**, add the **BigQuery Job User** role to the service account email.

- **`403 Access Denied: bigquery.tables.getData`:**
  - *Cause:* The service account or user lacks **BigQuery Data Viewer** on the project or target dataset.
  - *Workaround:* Grant **BigQuery Data Viewer** at the project level in **IAM** (or on the specific dataset via **Sharing -> Permissions** in BigQuery Console).

- **`Not found: Dataset ... was not found in location ...`:**
  - *Cause:* The **Location** field in Lytrize does not match the dataset's actual region (for example, typing `US` for a dataset created in `EU` or `asia-south1`).
  - *Workaround:* Leave **Location** blank so BigQuery resolves the dataset location automatically, or set it to the exact region shown on the dataset's **Details** tab in BigQuery Console.

- **Hyphenated Project IDs in custom LyQL queries:**
  - *Cause:* GCP Project IDs commonly contain hyphens (like `my-gcp-project-123`). Unquoted hyphens are parsed as minus signs in Standard SQL.
  - *Workaround:* Lytrize automatically backtick-quotes direct **Table** selections. In custom **LyQL (SQL query)** mode, wrap 3-part names in backticks (for example, `` SELECT * FROM `my-gcp-project-123.my_dataset.my_table` LIMIT 1000 ``).

- **Minimizing query cost / staying inside Free Tier:**
  - *Tip:* `Browse tables` uses BigQuery's free metadata API and scans 0 bytes. For very wide or multi-gigabyte tables, switch to **LyQL (SQL query)** and select only the columns and date range you need rather than pulling `SELECT *` with `Row limit = 0`.

- **Organization policy blocks Service Account key creation (`iam.disableServiceAccountKeyCreation`):**
  - *Workaround:* Use Option B (`gcloud auth application-default login`) instead of downloading a JSON key file.

## 6. Refreshing Saved Dashboards from Cloud Warehouses (Vault & Sync)

When your warehouse table grows (or you initially imported a small sample like 100 rows and now want the full table), refresh the saved session through **Vault & Sync** so all charts, KPIs, slicers, Applied Steps, dashboard title and tiling/freeform layout stay intact.

**Important:** Refreshing a session is a **two-step** process:
1. Open **Vault & Sync -> Update Session Dataset** and select your **Target session**.
2. Click **`Choose Database Table...`**, select your saved Databricks, Snowflake or BigQuery profile, pick the table (set **Row limit** to `0` if you want all rows) and click **`Load into Lytrize`**.
   - This **validates** the replacement dataset and displays a green compatibility summary (for example, `Dimensions: 100 x 42 -> 14,840 x 42`). It does **not** overwrite the dashboard yet.
3. Click **`Update & Refresh Dashboard`** directly below the green compatibility banner.
   - Lytrize replays saved Applied Steps and Derived Tables, saves the refreshed session and immediately syncs the new rows into **Data Studio** and **Board Canvas**.

You do **not** need to delete or reset any files under `~/.local/share/lytrize/` (Linux) or `%LOCALAPPDATA%\Lytrize` (Windows) when switching from a sample import to a full-table import.

## 7. Future Cloud Data Warehouses

As additional cloud data warehouse add-ons (such as **Amazon Redshift**, **ClickHouse** and **Trino / Presto**) are implemented and verified live, each will receive its own dedicated step-by-step setup and troubleshooting section in this guide.
