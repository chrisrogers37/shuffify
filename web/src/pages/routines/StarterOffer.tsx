import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import type { ApiClient } from "../../api/client";
import { ApiRequestError, NetworkError, retryDeadline } from "../../api/errors";
import { useServices, useSession } from "../../auth/SessionProvider";
import { readStarterEligibility, recordStarterVisit } from "./starter-client";

type Surface = "library" | "routines";
type Assertion = Parameters<typeof recordStarterVisit>[2];
type Offer = { actor: string; assertion: Assertion };
const reported = new WeakMap<ApiClient, WeakSet<object>>();
const backoff = [1200, 3000, 8000];

function report(api: ApiClient, surface: Surface, assertion: Assertion) {
  let assertions = reported.get(api);
  if (!assertions) {
    assertions = new WeakSet();
    reported.set(api, assertions);
  }
  if (assertions.has(assertion)) return;
  assertions.add(assertion);

  function submit(attempt: number) {
    void recordStarterVisit(api, surface, assertion).catch((error: unknown) => {
      const delay = backoff[attempt];
      const transient = error instanceof NetworkError ||
        (error instanceof ApiRequestError && (error.status === 429 || error.status >= 500));
      if (delay === undefined || !transient) return;
      const now = Date.now();
      const retryAt = Math.max(now + delay, retryDeadline(error, now) ?? 0);
      window.setTimeout(() => submit(attempt + 1), retryAt - now);
    });
  }

  submit(0);
}

function VisibleOffer({ surface, assertion }: { surface: Surface; assertion: Assertion }) {
  const { api } = useServices();
  const link = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    const node = link.current;
    if (!node) return;
    let inView = typeof IntersectionObserver === "undefined";
    function reportIfVisible() {
      if (inView && document.visibilityState === "visible") report(api, surface, assertion);
    }
    const observer = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([entry]) => {
      inView = entry?.isIntersecting ?? false;
      reportIfVisible();
    });
    observer?.observe(node);
    document.addEventListener("visibilitychange", reportIfVisible);
    reportIfVisible();
    return () => {
      observer?.disconnect();
      document.removeEventListener("visibilitychange", reportIfVisible);
    };
  }, [api, assertion, surface]);

  return (
    <Link
      ref={link}
      className={surface === "library" ? "sh-library-link" : "sh-button-secondary"}
      to={`/routines/starter?from=${surface}`}
      onClick={() => report(api, surface, assertion)}
    >
      Schedule your first shuffle
    </Link>
  );
}

export function StarterOffer({ surface, fallback }: { surface: Surface; fallback: ReactNode }) {
  const { api } = useServices();
  const session = useSession();
  const actor = session.status === "ready" && session.session.signed_in && session.session.setup.spotify_connected
    ? JSON.stringify([session.session.user.id, session.session.workspace.id])
    : "";
  const [offer, setOffer] = useState<Offer | null>(null);

  useEffect(() => {
    let active = true;
    setOffer(null);
    if (actor) {
      void readStarterEligibility(api, surface).then(
        (reply) => {
          if (active && reply.status === "eligible") setOffer({ actor, assertion: reply.assertion });
        },
        () => {},
      );
    }
    return () => {
      active = false;
    };
  }, [actor, api, surface]);

  return actor && offer?.actor === actor
    ? <VisibleOffer surface={surface} assertion={offer.assertion} />
    : fallback;
}
