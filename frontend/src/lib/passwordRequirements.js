export function passwordRequirements(password) {
  const length = Array.from(password).length;
  return [
    { label: "8 bis 128 Zeichen", met: length >= 8 && length <= 128 },
    { label: "Mindestens ein Großbuchstabe (A–Z)", met: /[A-Z]/.test(password) },
    { label: "Mindestens ein Kleinbuchstabe (a–z)", met: /[a-z]/.test(password) },
    { label: "Mindestens eine Zahl", met: /[0-9]/.test(password) },
    { label: "Mindestens ein Sonderzeichen", met: /[^A-Za-z0-9]/.test(password) },
  ];
}
