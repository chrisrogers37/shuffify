import { Link } from "react-router";

export function GuidePage() {
  return (
    <div className="sh-container legal-page">
      <article className="legal-document">
        <header className="legal-heading">
          <h1 tabIndex={-1}>Raccoon playlist guide</h1>
        </header>
        <div className="legal-copy sh-guide-copy">
          <section>
            <h2>Get started with Spotify</h2>
            <p>Raccoon is invitation-only. Once invited, sign in with the Google account that received the invitation. You’ll need Spotify Premium and your own app in the Spotify Developer Dashboard. Raccoon’s setup walks you through connecting that app to your Spotify account.</p>
            <p><Link to="/#access">Continue to sign in</Link></p>
          </section>
          <section>
            <h2>Example: refresh an everyday playlist</h2>
            <ol>
              <li>Use Raid to copy new songs from playlists you trust into a playlist called New finds.</li>
              <li>Use Drip to move a few songs from New finds to the top of Everyday mix. The rest of Everyday mix stays in order.</li>
              <li>Schedule Raid + Drip to repeat on a day and time you choose. Check Activity to see what each run changed.</li>
            </ol>
            <p><Link to="/#raid">See how Raid works</Link></p>
          </section>
          <section>
            <h2>Manage access and scheduled work</h2>
            <p>Open <Link to="/settings">Settings</Link> to pause new work, disconnect Spotify, or close your account. Sign back in with Google to manage your account while Spotify is disconnected.</p>
            <p><Link to="/privacy">Read about data retention and account closure</Link></p>
          </section>
        </div>
      </article>
    </div>
  );
}
