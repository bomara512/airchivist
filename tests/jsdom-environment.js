// Jest's simulated browser, with our own choice of jsdom. The ready-made
// jest-environment-jsdom is tied to an old jsdom that has a known vulnerability.
const { default: JSDOMEnvironment } = require('@jest/environment-jsdom-abstract');
const jsdom = require('jsdom');

module.exports = class extends JSDOMEnvironment {
  constructor(config, context) {
    super(config, context, jsdom);
  }
};
