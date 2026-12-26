const { permissions } = require('../../extension/manifest.json');

// Firefox drops an address it can't parse, such as one with a port, with only a warning.
test('every address in the permissions is one Firefox accepts', () => {
  const valid = /^(https?|wss?|file|ftp|\*):\/\/(\*|\*\.[^*/]+|[^*/:]+)\/.*$/;
  const addresses = permissions.filter(p => p.includes('://'));
  expect(addresses.filter(p => !valid.test(p))).toEqual([]);
});
