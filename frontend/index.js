import { authReady, fetchMe, goHome } from "/shared/js/auth.js";

// Someone who is already signed in does not need the welcome screen: send them to their own dashboard.
// Anyone else simply sees Login and Sign Up.
try {
  if (await authReady()) goHome(await fetchMe());
} catch {
  /* not signed in or session expired: stay on the welcome screen */
}
