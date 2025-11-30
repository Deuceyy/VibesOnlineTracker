# Vibes TCG Tracker - Community Edition

A community-powered match tracker for Vibes TCG with user accounts, deck sharing, and public stats.

## Features

- 🔐 **User Accounts** - Personal stats across sessions
- 📊 **Match Tracking** - Quick BO1 logging with play/draw tracking
- 📋 **Deck Import** - Paste your deck JSON from the game
- 🌐 **Public Decklists** - Share your decks with win rates
- 🐧 **Opponent History** - See what decks opponents usually play
- 📈 **Per-Deck Stats** - Track performance for each deck separately
- 🎨 **Vibes UI** - Purple/blue gradient matching the game

## Quick Start

```bash
pip install -r requirements.txt
python app.py
# Open http://localhost:5000
```

## Deploy to Railway

1. Push to GitHub (files at root level, not in a subfolder)
2. Go to [railway.app](https://railway.app)
3. New Project → Deploy from GitHub
4. Add a Volume mounted at `/app` for persistent data
5. Done!

## Decklist Import Format

From the game's export:
```json
{"deckName":"My Deck","counts":{"LilMoonlight":4,"LilSinger":3,...}}
```

## Project Structure

```
├── app.py              # Flask backend with auth & API
├── requirements.txt
├── Procfile
└── templates/
    ├── index.html      # Main app (SPA)
    └── shared_deck.html # Public deck view
```
