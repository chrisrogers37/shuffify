import { Link } from "react-router";

export function GuidePage() {
  return (
    <div className="sh-container legal-page">
      <article className="legal-document">
        <header className="legal-heading">
          <h1 tabIndex={-1}>raccoon.fm playlist guide</h1>
        </header>
        <div className="legal-copy sh-guide-copy">
          <section>
            <h2>Get started with Spotify</h2>
            <p>For your first sign-in, open the invitation link in your email and use the Google account that received it. The emailed link lets raccoon.fm verify your invitation. To use the playlist tools, you’ll need Spotify Premium and your own Spotify app for this workspace.</p>
            <ol>
              <li>Open your app in the Spotify Developer Dashboard, or create one for raccoon.fm.</li>
              <li>In raccoon.fm Settings, select Set up Spotify. Copy the redirect URI that raccoon.fm shows into your app’s Dashboard settings. If Spotify asks for an allowed user, add the Spotify account you’ll connect.</li>
              <li>Paste the Dashboard app page address into raccoon.fm and continue to Spotify to authorize access. Keep your client secret in Spotify.</li>
            </ol>
            <p><Link to="/signin">Sign in to an existing account</Link></p>
          </section>
          <section>
            <h2>Example playlist routine</h2>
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
