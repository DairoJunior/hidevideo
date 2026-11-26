'use strict';

// Customer-visible code is inspectable. Keep original-source maps and identifiable
// private credentials out of delivered bytes, including otherwise approved assets.
const credentialNames = [
  'HIDEZ_RESEND_API_KEY', 'HIDEZ_CHECKOUT_ENCRYPTION_KEY',
  'HIDEZ_HUBLA_WEBHOOK_TOKEN', 'HIDEZ_LASTLINK_WEBHOOK_SECRET',
  'HIDEZ_STRIPE_SECRET_KEY', 'HIDEZ_STRIPE_WEBHOOK_SECRET',
];

function checkDistributedText(filename, data, env = process.env) {
  const text = data.toString('utf8');
  const sourceMap = /(?:\/\/[#@]|\/\*[#@])\s*sourceMappingURL\s*=/i;
  const privateKey = /-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY(?: BLOCK)?-----/;
  const paymentSecret = /\b(?:(?:sk|rk)_(?:live|test)_|whsec_)[A-Za-z0-9_]{16,}/;
  const configuredSecret = credentialNames.some(name => typeof env[name] === 'string' && env[name].length >= 16 && text.includes(env[name]));
  if (configuredSecret || sourceMap.test(text) || privateKey.test(text) || paymentSecret.test(text)) {
    throw new Error('Material privado em arquivo de distribuição: ' + filename);
  }
}

module.exports = {checkDistributedText};
