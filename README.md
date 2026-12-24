# FilmFlicks

FilmFlicks recommends movies, TV shows, and anime based on your taste. Link accounts with a friend to find titles you both like.

[Website](https://filmflicks.dagmawidelelegne.com)

## Features

- Choose genres during onboarding, with separate options for Anime and Other Animation.
- Browse recommendations in Discovery, open a card for details, and like, dislike, or undo your last swipe.
- Search the catalog, check streaming availability, and browse your liked titles.
- Share a title from Discovery or Liked. Signed-in recipients can like or dislike it on their own account.
- Share your liked list with a link. Anyone who has the link and signs in can see updates until you turn off sharing.
- Enter a friend’s code under **Account → Linked accounts**. Once they accept, **Liked → Mutual likes** shows only the titles you both liked, newest matches first. Either person can unlink.
- Sign in with Google, view personal statistics, manage or delete your account, and visit the public About page for data credits.

## How recommendations work

The [recommender](backend/recommender.py) uses cosine similarity to match your selected genres and compare titles, keywords, and overviews encoded with TF-IDF. Close matches to your likes rank higher, while matches to your dislikes rank lower. Ratings, vote counts, popularity, and your preferences for genre, language, format, and release period also influence the ranking.

When titles in your selected genres are available, Discovery draws each pick with a **50%** chance of focusing on one genre, **30%** of mixing interests, and **20%** of exploring. Genres with higher like rates on focused picks appear more often in that mode. Discovery favors variety by comparing candidates with recently shown and queued titles.

## Tech stack

- **Frontend:** Next.js, React, TypeScript, Tailwind CSS, NextAuth.
- **Backend:** Python, FastAPI, SQLAlchemy, scikit-learn.
- **Database:** PostgreSQL 16.
- **Deployment:** Docker Compose on AWS EC2, Caddy HTTPS, GitHub Actions, GHCR, and AWS Systems Manager.

The current backend entry point is `backend/api_server_pg.py`. Older SQLite and CSV utilities remain from the original version.

## Run locally with Docker

Start Docker Desktop's Linux engine. You will also need a Google OAuth client and, to collect a new catalog, a TMDB API read access token.

```bash
git clone https://github.com/DagmawiDelelegne/FilmFlicks.git
cd FilmFlicks
```

### 1. Configure local environment files

Create `backend/.env`:

```dotenv
INTERNAL_API_SECRET=replace-with-a-long-random-secret
FRONTEND_URL=http://localhost:3000
TMDB_ACCESS_TOKEN=your-tmdb-read-access-token
```

Create `frontend/.env.local`:

```dotenv
NEXTAUTH_SECRET=replace-with-a-different-long-random-secret
AUTH_GOOGLE_ID=your-google-client-id
AUTH_GOOGLE_SECRET=your-google-client-secret
BACKEND_INTERNAL_SECRET=use-the-same-value-as-INTERNAL_API_SECRET
```

Use the same internal secret in both files. Compose supplies the database connection, backend URL, and local NextAuth URL. Configure Google's OAuth redirect URI as `http://localhost:3000/api/auth/callback/google`. Keep environment files out of Git.

### 2. Build the app and initialize or update PostgreSQL

Run these commands from the repository root:

```bash
docker compose build backend frontend
docker compose up -d --wait postgres
docker compose run --rm --no-deps backend python create_tables.py
```

For an existing local database, this step adds the account links table and assigns friend codes to existing users. If your catalog is already loaded, skip the import and run `docker compose up -d`.

### 3. Load the media catalog

Catalog JSON files are generated locally and are not included in Git. Put `movies.json` and `shows.json` in `backend/media_collection/data/`. To collect them from TMDB, first create that directory, then run:

```bash
docker compose run --rm --no-deps -v ./backend/media_collection/data:/app/media_collection/data backend python media_collection/collect_media.py
```

Import the files and start the app:

```bash
docker compose run --rm --no-deps -v ./backend/media_collection/data:/app/media_collection/data:ro backend python import_media.py
docker compose up -d
```

Open the [app](http://localhost:3000), [API docs](http://localhost:8001/docs), or [pgAdmin](http://localhost:5052). The importer skips existing `(media_type, tmdb_id)` records.

After changing application code, rebuild the affected containers:

```bash
docker compose up -d --build backend frontend
```

## Deployment

[GitHub Actions](.github/workflows/ci.yml) runs backend tests, frontend lint/type checks, frontend tests, and a production build. When those checks pass on a push to `main`, the workflow publishes commit-tagged images to GHCR and deploys to EC2 through AWS Systems Manager.

[The deployment script](scripts/deploy.sh) backs up PostgreSQL and the previous configuration, runs `create_tables.py` to apply schema updates, checks container health, and attempts an app rollback if startup fails. Production uses `docker-compose.production.yml`, `Caddyfile`, and a private `.env.production` on the server.

## Screenshots

![Discovery page](docs/image.png)
![Liked media](docs/image-1.png)
![Search](docs/image-2.png)
![Account](docs/image-3.png)
![Stats](docs/image-4.png)

## Data sources

Movie, TV, and anime metadata and posters come from [TMDB](https://www.themoviedb.org/). Streaming availability data is provided by [JustWatch](https://www.justwatch.com/) through TMDB.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Contributors

FilmFlicks started as a collaborative group project developed by:

- [Dagmawi Delelegne](https://github.com/DagmawiDelelegne)
- [Adrien Baumert](https://github.com/abaumer1)
- [Phillip Henry](https://github.com/phenry3)
- [Abdullah Gill](https://github.com/GillAbdullah)
- [Nate Von Hagen](https://github.com/NateVonHagen)
- [Kamal Korabathina](https://github.com/kkoraba1)

### Continued development

After the group project, I migrated FilmFlicks to PostgreSQL, improved the recommender, added sharing and account linking, and set up CI/CD for AWS deployments.
