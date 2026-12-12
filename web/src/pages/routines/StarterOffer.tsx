import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import type { ApiClient } from "../../api/client";
import { ApiRequestError, NetworkError, retryDeadline } from "../../api/errors";
import { useServices, useSession } from "../../auth/SessionProvider";
import {
  readStarterEligibility,
  recordStarterVisit,
  type StarterAssertion,
  type StarterSurface,
} from "./starter-client";

type Offer = { actor: string; assertion: StarterAssertion; scope: string };
const reported = new WeakMap<ApiClient, WeakSet<StarterAssertion>>();
const backoff = [1200, 3000, 8000];

function report(
  api: ApiClient,
  surface: StarterSurface,
  assertion: StarterAssertion,
  onIneligible?: () => void,
) {
  let assertions = reported.get(api);
  if (!assertions) {
    assertions = new WeakSet();
    reported.set(api, assertions);
  }
  if (assertions.has(assertion)) return;
  assertions.add(assertion);

  function submit(attempt: number) {
    void recordStarterVisit(api, surface, assertion).catch((error: unknown) => {
      if (
        error instanceof ApiRequestError &&
        error.status === 409 && error.error.error_code === "starter_ineligible"
      ) {
        onIneligible?.();
        return;
      }
      const delay = backoff[attempt];
      const transient = error instanceof NetworkError ||
        (error instanceof ApiRequestError && (error.status === 429 || error.status >= 500));
      if (delay === undefined || !transient) return;
      const now = Date.now();
      const retryAt = Math.max(now + delay, retryDeadline(error, now) ?? 0);
      // The visit was already exposed. Its bounded retries can finish after navigation.
      window.setTimeout(() => submit(attempt + 1), retryAt - now);
    });
  }

  submit(0);
}

function VisibleOffer({ surface, assertion, scope, dismiss }: {
  surface: StarterSurface;
  assertion: StarterAssertion;
  scope: string;
  dismiss: (assertion: StarterAssertion) => void;
}) {
  const { api } = useServices();
  const link = useRef<HTMLAnchorElement>(null);
  const reportOnClick = useRef<(() => void) | null>(null);

  useEffect(() => {
    const node = link.current;
    if (!node) return;
    const refresh = new AbortController();
    let followed = false;
    let mounted = true;
    let next: (() => void) | null = () => report(api, surface, assertion, () => {
      if (followed) {
        refreshEligibility();
      } else {
        next = refreshEligibility;
        reportIfVisible();
      }
    });

    function reportIfVisible() {
      if (!next || refresh.signal.aborted || document.visibilityState !== "visible") return;
      const bounds = node?.getBoundingClientRect();
      if (
        !bounds || !bounds.width || !bounds.height ||
        bounds.bottom <= 0 || bounds.right <= 0 ||
        bounds.top >= window.innerHeight || bounds.left >= window.innerWidth
      ) return;
      const action = next;
      next = null;
      action();
    }

    function refreshEligibility() {
      void readStarterEligibility(api, surface, { signal: refresh.signal }).then((reply) => {
        if (refresh.signal.aborted) return;
        if (reply.status !== "eligible" || reply.scope !== scope) {
          if (mounted) dismiss(assertion);
          return;
        }
        if (followed) {
          report(api, surface, reply.assertion);
          return;
        }
        next = () => report(api, surface, reply.assertion);
        reportIfVisible();
      }, () => {});
    }

    const observer = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting) reportIfVisible();
    });
    if (!observer) {
      window.addEventListener("scroll", reportIfVisible, true);
      window.addEventListener("resize", reportIfVisible);
      queueMicrotask(reportIfVisible);
    }
    observer?.observe(node);
    document.addEventListener("visibilitychange", reportIfVisible);
    reportOnClick.current = () => {
      reportIfVisible();
      followed = true;
    };
    return () => {
      reportOnClick.current = null;
      mounted = false;
      if (!followed) refresh.abort();
      observer?.disconnect();
      window.removeEventListener("scroll", reportIfVisible, true);
      window.removeEventListener("resize", reportIfVisible);
      document.removeEventListener("visibilitychange", reportIfVisible);
    };
  }, [api, assertion, dismiss, scope, surface]);

  return (
    <Link
      ref={link}
      className={surface === "library" ? "sh-library-link" : "sh-button-secondary"}
      to={`/routines/starter?from=${surface}`}
      onClick={() => reportOnClick.current?.()}
    >
      Schedule your first shuffle
    </Link>
  );
}

export function StarterSetupLink({ surface }: { surface: StarterSurface }) {
  const session = useSession();
  const paused = session.status === "ready" && session.session.signed_in &&
    session.session.setup.routine_starter_enabled === false;
  return (
    <Link
      className={surface === "library" ? "sh-library-link" : "sh-button-secondary"}
      to="/routines/starter"
    >
      Schedule a shuffle{paused && " · Setup paused"}
    </Link>
  );
}

export function StarterOffer({ surface }: { surface: StarterSurface }) {
  const { api } = useServices();
  const session = useSession();
  const actor = session.status === "ready" && session.session.signed_in &&
      session.session.setup.spotify_connected && session.session.setup.routine_starter_enabled === true
    ? JSON.stringify([session.session.user.id, session.session.workspace.id])
    : "";
  const [offer, setOffer] = useState<Offer | null>(null);
  const dismiss = useCallback((assertion: StarterAssertion) => {
    setOffer((current) => current?.assertion === assertion ? null : current);
  }, []);

  useEffect(() => {
    let active = true;
    setOffer(null);
    if (actor) {
      void readStarterEligibility(api, surface).then(
        (reply) => {
          if (active && reply.status === "eligible")
            setOffer({ actor, assertion: reply.assertion, scope: reply.scope });
        },
        () => {},
      );
    }
    return () => {
      active = false;
    };
  }, [actor, api, surface]);

  return actor && offer?.actor === actor
    ? <VisibleOffer surface={surface} assertion={offer.assertion} scope={offer.scope} dismiss={dismiss} />
    : <StarterSetupLink surface={surface} />;
}
