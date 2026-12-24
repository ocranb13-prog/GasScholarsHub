# Login setup: Google, Apple ("iCloud") and phone number

## How sign-in works

| Who | Methods | Why |
|---|---|---|
| **Customers** | Google, Apple, or phone number (SMS code) | Easiest for the public |
| **Station admins, sales staff, delivery operators, Super Admins** | Email + password (MFA recommended) | These accounts hold power or money; they are created by approval, never self-registered |

- The browser proves *who* someone is. Only the backend decides their **role**. A social login can only ever create a *customer*, and any email that belongs to a staff account is refused.
- Phone sign-in uses Arkesel SMS codes, not Firebase's built-in phone auth.
- **One person, one account.** Customers who joined with Google or Apple can add a verified phone number (`POST /customers/phone/otp/request` then `/customers/phone/verify`). After that, signing in by phone leads to the same account, not a duplicate. The customer app (Phase 3) will show this as an "Add your phone number" step before the first order, because delivery and SMS updates need a verified number.

## 1. Google (about 3 minutes, free)

1. Firebase console, project `gas-system-a8578`, Build, Authentication, Sign-in method, **Google**, Enable.
2. Choose a project support email (use a Scholars Hub address) and Save.
3. Settings tab, **Authorized domains**, Add domain: your Render hostname (for example `gsh.onrender.com`) and your custom domain when you have one. `localhost` is there by default for testing.

## 2. Apple (needs a paid Apple Developer membership)

"iCloud login" is **Sign in with Apple**. Apple requires a paid **Apple Developer Program** membership (annual fee; check apple.com/programs for the current price). Use a Scholars Hub-owned Apple ID so the company, not a person, owns it.

In developer.apple.com, Certificates, Identifiers & Profiles:

1. **App ID**: Identifiers, add an **App IDs**, type App, enable the **Sign in with Apple** capability. (Needed as the "primary" ID even for a website-only product.)
2. **Services ID** (this is the web login ID): Identifiers, add **Services IDs**, for example `org.scholarshub.gsh.web`. Enable **Sign in with Apple**, click Configure:
   - Primary App ID: the one from step 1
   - Domains: `gas-system-a8578.firebaseapp.com`
   - Return URL: `https://gas-system-a8578.firebaseapp.com/__/auth/handler`
3. **Key**: Keys, add a key, enable **Sign in with Apple**, choose the primary App ID, Register, **download the `.p8` file once** (Apple will not show it again) and note the **Key ID**.
4. Note your **Team ID** (top right of the developer account, or Membership details).

In Firebase console, Authentication, Sign-in method, **Apple**, Enable, then enter: Services ID, Apple Team ID, Key ID, and paste the contents of the `.p8` private key. Save.

Apple behaviours to expect:
- Users may choose **Hide My Email**; their email will be an Apple relay address. That is fine; orders and delivery rely on their verified phone number.
- Apple gives the user's **name only on the very first sign-in**.
- The `.p8` key is a secret: store it in a password manager, never in Git.

## 3. Phone number (already built)

Needs: an **Arkesel** account with SMS credit and an approved **Sender ID**, and `ARKESEL_API_KEY` set on the backend. No Firebase Phone provider is required.

## 4. Account-linking setting (Firebase, Authentication, Settings, User account linking)

Leave the default **Link accounts that use the same email address**. The backend refuses to create a customer from any email that already belongs to a staff account, whichever setting you choose.

## 5. Testing checklist

- [ ] Google login on desktop creates a customer and reaches the "being rolled out" notice (customer app is Phase 3)
- [ ] Apple login the same
- [ ] Phone login works; Google/Apple user adds a phone, then phone login opens the same account
- [ ] A staff email trying Google gets "staff login" message, not a customer account
- [ ] The pop-up opens from a tap on an iPhone (Safari) and Android Chrome
- [ ] Suspended customer cannot sign in by any method

## Known limits

- Sign-in uses a **pop-up**. If a browser blocks pop-ups, the user sees a clear message. Redirect-based sign-in on a host other than Firebase Hosting is unreliable in browsers that block third-party storage, so it is intentionally not used.
- Android/iOS native apps would need their own Google/Apple configuration later.
