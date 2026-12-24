# Website changelog

Every version of localtc.tech, newest first. It carries the same version as LocalTC; the website's changelog page
(Website) is built from this file.

## [0.6.4] - Upcoming

### Changed
- **The install page** says what uninstalling LocalTC removes, and what you can keep.
- **The privacy page** says what a ChatGPT sign-in is and where it's kept, and no longer lists Pollinations.
- **The Flight Tracker pauses when nobody's there:** after 30 minutes without a click, tap or key on the page it stops
  following the flight and asks "Still watching?", and **Resume** picks it up again. A tracker in a tab you're not
  looking at already let go.
- **Three trackers on one flight at most** (the phone's and the website's together): a fourth closes the one opened
  longest ago, which says "Opened on another device" and waits for **Resume**.
- **Live Flights shows each aircraft where it is by now:** moved on from its last position by how old that is, so it
  glides on without jumping back. The line of the flight you picked moves with it. The map asks for the flights every 30 seconds instead of 15.
- **The Flight Tracker starts at once:** the aircraft is there as the page opens, not a few seconds later, and a call
  typed on it goes out straight away (with the next version of LocalTC).
- **X-Plane 12 beside MSFS 2020 and 2024 everywhere:** the headline ("Free AI ATC for MSFS and X-Plane, completely
  locally."), the page titles and descriptions, the install requirements, the status list (what works in X-Plane, and
  what's still MSFS's only: LocalTC's own traffic, the ground crew, the taxi arrows and the toolbar panel), the account
  page, the terms (X-Plane is Laminar Research's trademark) and llms.txt.

## [0.6.2] - 2026-12-08

### Added
- **A blog post on the next update:** why LocalTC's model on your PC is now Qwen3 1.7B instead of Llama 3.2 3B (lighter,
  quicker, the sim first on the graphics card), what's asked when you update, and what else is in 0.6.2.

### Fixed
- **Live Flights across the date line:** a flight from Beijing to Anchorage had its path and route drawn over Asia,
  a world away from the aircraft over Alaska, with the route's fix names piled up at the map's edge. The route now
  meets the aircraft on whichever side it is, and is whole wherever the map is panned.
- **Fix names don't pile up:** a name that would sit on another is hidden until you zoom in.
- **The features fit the page again:** the copilot's chapter and every one after it had been squeezed into the last
  tile of ATC's (taxi guidance, whose words had gone), their text a word a line beside the photos. The section's
  heading is "Features".
- **The Flight Tracker's traffic is readable at a busy airport:** each aircraft's name by how close in the map is (the
  parked ones' only close in, those in the air further out), one that would sit on another's left off (never the
  aircraft), and no "GND" beside the ones on the ground.
- **The maps show again:** Live Flights, the Flight Tracker and the dashboard's maps were squares of "Access blocked":
  their pages send no referrer, and OpenStreetMap's tile servers now refuse a tile asked for without one. The tiles
  go with the site's address (localtc.tech, never the page's); everything else still sends none.

### Changed
- **Parked aircraft on the maps are purple**, not grey: grey ones blended into the map (the Flight Tracker, Live
  Flights and the dashboard, as on the app's Live Map).
- **No more update banner:** the bar along the bottom of every page telling 0.4 to 0.5.2 where to find the new
  version is gone.
- **The home page says ATC speaks your language:** the status, the features (a tile of its own, and "In your
  language" with ATC beside the copilot and crews) and the app window's Quick Settings ("ATC's language").

## [0.6.0] - 2026-11-23

### Added
- **Live Flights (localtc.tech/live):** a public map of the LocalTC pilots flying right now who chose to share their
  flight. Counts along the top (live, IFR, VFR, airborne, on the ground, helicopters), each aircraft drawn by its
  type and heading, and a card for a flight with its callsign, aircraft, pilot, the controller they're talking to,
  speed, altitude, heading and route, and the line from departure to arrival. Every visit opens with a note that
  only pilots who chose to share are on it and positions may be delayed. It's in the menu of every page.
- **Live Flights' card shows the real route:** the route the pilot filed, fix by fix with each fix named, every leg
  along the curve of the earth (a dashed great circle from departure to arrival when there are no fixes), the
  airline's logo, and the pilot's tags ("Streamer", "Contributor") beside the aircraft and IFR chips.
- **An Admin page on the dashboard,** for LocalTC's admins only: an overview (accounts, flights, replays, shares,
  followers, who's sharing), Live Flights (pause it for everyone, take a flight down, turn an account's sharing off), and
  every account (search, its devices and latest flights, tags shown on its Live Flights card, sign it out everywhere,
  delete it).
- **The Admin page's accounts** sort by any column (a click on its name, again for the other way), page with Previous
  and Next, say what they're sorted by, and show whether each account's app has Discord Rich Presence on.
- **The Flight Tracker's map key folds again:** "Map key" hid only part of it.
- **A menu on phones and tablets:** below 1080 px the header's links fold behind a menu button (with Dashboard and
  Discord on a phone), each a full-width row easy to tap, opened and closed with the keyboard too (Escape closes it).
  They were hidden altogether on a phone. "Why not a subscription" and "Status" left the header.
- **The dashboard's Live Flights choices** (Account): off, the next flight only or every flight, hide the route or
  name, the delay, and Stop sharing, which takes the flight off the map at once. The privacy policy, terms and cookie
  policy say what's shared and for how long.
- **The blog's getting-started video:** a post with the tutorial, from the install to the first flight, with a link
  to each chapter. A YouTube link on a line of its own in a post is shown as the video, which is loaded from YouTube
  only once its play button is pressed (the cookie and privacy pages say so).

- **Live Flights draws the path flown:** a solid line from where the flight started (the taxi too) to the aircraft,
  and the way still to go dashed from the aircraft, through the filed route's fixes still ahead or straight to the
  destination. The map opens on the whole world, and zooms in close enough to see an airport's taxiways.
- **"Show upcoming versions" on the changelog:** a tick above the versions, for all three tabs; what's done but not
  released is hidden until it's ticked, the choice is remembered, and a link to an upcoming version ticks it.
- **The home page's app window can be used:** its tabs (ATC, Quick Settings, Live Map, EFB, Airport Lookup, Logbook)
  open by a click or the arrow keys, each with a look at that part of the app; Quick Settings' switches switch, and
  Airport Lookup finds a few airports by their codes. The Live Map tab is a real screenshot of the app's Live Map,
  from a flight from Des Moines to Joplin.

### Changed
- **The privacy policy on stopping Live Flights:** in the app's Settings or on the dashboard (the app's "Sharing live"
  badge is gone).
- **The home page's top:** "Free AI ATC for MSFS, completely locally." on its own, larger, over one photo that stays
  put (the slideshow, the line above the headline and the four chips under the buttons are gone). "Download for
  Free", with the Windows logo, downloads the installer.
- **"LocalTC" is white** beside the tower logo, on every page.
- **The home page's status and features** list what's come since: VATSIM and IVAO controllers, the arrival sequence,
  apron controllers, each country's own ATC voice, the turnaround timeline, cabin incidents, traffic that waits for its clearances, taxi arrows,
  the panel on the sim's toolbar and Live Flights. The install section says what the setup guide adds after the
  installer (the models, Ollama, GPU support).

### Fixed
- **The headline's "y" was cut off below the line** once its words had come in.
- **The changelog's tabs** stopped working when the page was opened without a version in its address.

### Removed
- **The "Is this a free AI ATC for MSFS?" section and the comparison page (free-atc-msfs):** search engines know
  LocalTC by name now.

## [0.5.8] - 2026-11-17

### Fixed
- **The live map's gate:** a gate you asked for at the destination is shown as "your expected gate", "where ground
  sent you" once ground has.
- **The Flight Tracker's map** no longer piles labels on one another: where a centre's name, a fix or a badge would
  cover another, the less important is hidden until you zoom in.

## [0.5.5] - 2026-11-02

### Changed
- **For MSFS 2020 and 2024:** the pages say so, no longer 2024 alone.
- **The Discord buttons** on every page go to the server's new invite link.

## [0.5.3] - 2026-10-30

### Added
- **A notice on every page for LocalTC 0.5.2, 0.5.0 and 0.4**: those versions say a new version only in Settings → Updates,
  never by themselves, so the site says where to look (and links the new setup). Closed with the ✕, it stays closed.

## [0.5.2] - 2026-10-29

### Added
- **A blog post for LocalTC 0.5.0**: what's new, and how to get it.
- **The blog's authors can edit and delete every post**, the site's own too (the ones written in the repository): an
  edit keeps the post's date and isn't emailed to the followers as a new post, and a deleted post stays gone.

### Fixed
- **A change on the blog shows at once**: after an edit or a deletion, the list could show the old posts for up to a
  minute.

## [0.5.0] - 2026-10-26

### Added
- **The new setup on the download pages**: the home page's install steps and the dashboard's Download tab say what
  LocalTC-Setup.exe does now (everything LocalTC needs to start, nothing downloaded) and that the app's setup guide
  downloads the models, the language model's engine and GPU support.
- **The Flight Tracker draws aircraft as what they are**: an airliner, a widebody, a regional or business jet, a
  turboprop, a light aircraft or a helicopter, the traffic and your own aircraft (a Cessna was an airliner).
- **The Flight Tracker's taxi route** is a bold green line, outlined, and the other aircraft's labels sit in boxes that read over the map.
- **A new logo**: a control tower, across the site, its icon and the link preview.
- **Weather, areas & NOTAMs on the Flight Tracker**: a button shows the SIGMETs, TFRs and restricted areas around the flight and its airports' NOTAMs (a closed runway red), from what the app sends on.
- **The Flight Tracker shows ATC's hold and reroutes**: the racetrack with its fix and EFC, and a direct or vectors
  around an area as a line, as the app's Live Map does.
- **ChartFox sign-in for the app**: the account server holds ChartFox's client secret and does the sign-in's exchange,
  so the app's EFB can show your ChartFox charts; the tokens wait a few minutes for the app to collect them once, and
  nothing is kept after. No LocalTC account needed.
- **The phone's EFB through the account**: its checklist commands, notes, gate requests and notes to Ops wait for the
  app like a typed call, and the EFB as the app has it is passed on to the phone, held in memory only.
- **One changelog for everything**: the changelog page has a section each for the Website, the Companion App and
  the Main App, each with its own versions and its upcoming one.
- **A shared flight's whole replay** shows the map, the aircraft pointing the way it flies, and the calls and phases
  along the timeline in their places.

- **Real flights on the home page**: screenshots from the developer's own MSFS 2024 flights behind the hero (a
  slideshow that slowly pushes in), beside each group of features, and behind the local, install and support bands.
- **Gate to gate, station by station**: the eight controllers from clearance to the gate, each with a photo of that
  part of a flight and its call typed out in the callsign of the airline in the photo; it plays through by itself, or
  pick a leg.
- **The blog** (localtc.tech/blog): news about LocalTC, newest first, a post at a time. Its author writes on the page
  itself, signed in: a title, a summary, a cover picture and the post, with buttons for headings, bold, links, lists
  and quotes, a live preview, and pictures dropped, pasted or picked (made smaller first, then kept by the account
  server). Only the blog's author's account can write; anyone can read what's published. Posts can also be written in
  the repository (blog-posts.json).
- **Stats on the dashboard**: the logbook in numbers. Equator and date-line crossings, the farthest north and south,
  time since the last flight, the longest gap and streak, the countries flown to (out of 197) with a passport stamp
  each by continent, the top airlines and aircraft, short, medium and long flights, flights per year, a year of days
  flown, a carbon estimate, and from the sim the softest landing, the fuel burned, the top speed, night landings,
  time in cloud, the coldest air and the strongest wind. Only with Stats and metrics on in the app; off, the page says
  how to turn it on and the account holds none of it.
- **Download on the dashboard**: the installer, the version it gets, what it needs and does, updating, and the other
  ways to run it.
- **Every Wrapped**: any week, month or year can be opened back to the first flight, not only the last one, and
  "All weeks" (or months, years) charts the flights in each to pick one from.
- **Reactions and readers on the blog**: under each post, like, love, cleared for takeoff and applause, one of each per
  reader and no account needed; each post counts its readers, which its author sees on the blog. Nothing is kept on
  the reader's device: the server knows a reader only by a salted hash.
- **Follow the blog**: a small Follow button emails each new post to your account's address, from
  marketing@localtc.tech, once, the first time it's published; every email has a link that stops them, no sign-in
  needed. Signed out, it offers the sign-in and brings you back to follow.
- **A page for addresses that don't exist**: "Say again?", the address read back like a radio call, and the way home,
  in place of GitHub's.
- **The LocalTC Discord**: a button in every page's header, on the home page and on the Dashboard's Support page.
- **Attach anything to a support message** on the Dashboard: a session export, logs or screenshots, up to 5 files and
  25 MB.
- **A world map on Stats**: the countries flown to, shaded by visits.

### Changed
- **More life on the home page**: the header turns to glass as you scroll, with a line for how far down you are; the
  headline arrives word by word, the radio log leans toward the pointer, the photos move slower than the page, cards
  catch a light under the pointer, sections arrive with a blur, the subscription sum counts up, and light drifts
  behind every page. All of it stands still with reduced motion.
- **The pricing page's head** has a photo behind it.
- **Why pay monthly, install and where it is, redone**: one spacing for every section, LocalTC beside a subscription
  with a tick or a cross on each row, the subscription sum beside a photo with LocalTC's $0, the install steps joined by
  a line, and what works today ticked off beside what's still on the way.
- **The features in even pairs**: the copilot answers questions about the flight, and LocalTC flies on the grammar
  alone without a model.
- **No em dashes anywhere on the site.**
- **The changelog shows what's coming**: the upcoming version is on the page first, filled in as the work is done, and one product's tab is always the one showing.
- **Wrapped's icon** on the Dashboard is a gift box, no longer bars that looked like a phone's signal.

### Fixed
- **The browser tab's icon is the new logo**: browsers kept the old one, so the icon has a new address, and
  `favicon.ico` (which browsers ask for on their own) is the tower too.
- **The logbook map**: every route is one unbroken line from its airport. Where the routes go all the way round the world, the map is cut where the fewest of them cross, and a route over the cut runs on to its airport drawn again there. The busiest airports' dots no longer grow so large, and an airport's visits count landing there (or a first departure), not flying in and out again as two.
- **The pricing page's "Most popular" ribbon** shows whole again, over the card's top edge.

## [0.4.0] - 2026-09-28

### Added
- **The Flight Tracker full screen** (/tracker): the map takes the screen, with the traffic labelled, and the radio
  and intercom beside it.
- **Talk to ATC and the copilot from the Flight Tracker.**
- **The whole replay on a shared flight's page**, or the short one that plays by itself.
- **Wrapped goes back in time**, and **replay speeds from 0.5× to 1024×**.

### Changed
- The pages have addresses without `.html` (localtc.tech/dashboard, /tracker); the old ones still work.

### Fixed
- The path flown kept its start on long flights, and the part flown before the Flight Tracker was opened.
- The map across the date line.

## [0.3.2] - 2026-09-25

### Added
- **Share a flight**: a public card for any flight at a link like `localtc.tech/f/…`, and a page with more.
- **ATC Wrapped**: a week, month or year of flying as a story.
- **Display name** (Dashboard → Account), shown on what you share.

### Fixed
- Pages no longer mix a new page with an old cached script.
- The Dashboard on a phone no longer scrolls sideways.

## [0.3.0] - 2026-09-23

### Added
- **The Dashboard** (was Logbook), behind the sign-in: a live Flight Tracker, the logbook, and Support.

## [0.2.0] - 2026-09-22

### Added
- **An optional account** that copies the logbook to localtc.tech.
