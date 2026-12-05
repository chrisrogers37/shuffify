const commonDomains = [
  "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com",
  "aol.com", "live.com", "msn.com", "me.com", "proton.me",
];
const knownDomains = new Set([...commonDomains, "mail.com", "email.com", "ymail.com", "my.com"]);

function oneEditApart(typed: string, expected: string): boolean {
  if (Math.abs(typed.length - expected.length) > 1) return false;
  let i = 0;
  while (i < typed.length && i < expected.length && typed[i] === expected[i]) i++;
  if (typed.length > expected.length) return typed.slice(i + 1) === expected.slice(i);
  if (typed.length < expected.length) return typed.slice(i) === expected.slice(i + 1);
  return typed.slice(i + 1) === expected.slice(i + 1)
    || (typed[i] === expected[i + 1] && typed[i + 1] === expected[i]
      && typed.slice(i + 2) === expected.slice(i + 2));
}

export function suggestAddress(email: string): string | undefined {
  const at = email.lastIndexOf("@");
  const domain = email.slice(at + 1).toLowerCase();
  if (knownDomains.has(domain) || !domain.includes(".")) return undefined;
  const match = commonDomains.find((candidate) => oneEditApart(domain, candidate));
  return match ? email.slice(0, at + 1) + match : undefined;
}
