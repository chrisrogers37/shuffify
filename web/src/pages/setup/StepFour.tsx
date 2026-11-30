import { Link } from "react-router";
import { Button } from "../../components/ui/controls";
import { ConnectNotice } from "./notices";
import { Panel, SignedInAs, StepPage } from "./parts";

/** A same-tab GET, so Spotify's pages sit in this tab's history and Back returns here. */
export function ConnectForm() {
  return (
    <form action="/spotify/connect" method="get" data-navigation>
      <Button type="submit">Connect Spotify</Button>
    </form>
  );
}

export function StepFour() {
  return (
    <StepPage
      step={4}
      eyebrow="Step 4 · Connect"
      title="Connect your Spotify account"
      lead="You'll sign in on Spotify's site through the app you just made, then come straight back."
    >
      <ConnectNotice />
      <section className="sh-surface sh-spotify-setup-panel">
        <ConnectForm />
        <SignedInAs />
        <p>
          <Link to="/setup/3">Change the client ID (step 3)</Link>
        </p>
      </section>
      <Panel title="If Spotify stops on its own page">
        <p>
          Both of Spotify's error pages begin “INVALID_CLIENT”. To come back
          from either one, use your browser's Back button.
        </p>
        <dl className="sh-spotify-setup-dead-ends">
          <div>
            <dt>“INVALID_CLIENT: Invalid redirect URI”</dt>
            <dd>
              The redirect URL isn't saved exactly. Go to{" "}
              <Link to="/setup/2">step 2</Link>, paste the URL exactly and save
              it.
            </dd>
          </div>
          <div>
            <dt>“INVALID_CLIENT: Invalid client”</dt>
            <dd>
              Spotify doesn't know this client ID. Go to{" "}
              <Link to="/setup/3">step 3</Link> and check it.
            </dd>
          </div>
        </dl>
      </Panel>
      <div className="sh-spotify-setup-footer">
        <Link className="sh-button-secondary" to="/setup/3">
          Back
        </Link>
      </div>
    </StepPage>
  );
}
