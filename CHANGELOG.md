# Changelog

## 0.1.1

- With a visible browser, a message shown for a short time was sometimes missed: checks are no longer slowed down.
- An HTTP code is read again when all the responses have arrived, so that a late error cannot be missed.
- On a slow computer, requests sent automatically by the page are no longer attributed to a click.
- "Element not found" is no longer said when the element is there but the page is too slow.
- On Windows, paths are shown the same way as on other systems.
- Links to the source code and to the page where problems are reported.

## 0.1.0

First public version.

- Record a page once: selectors, steps, data, HTTP requests.
- Replay as functional tests, with video, network details and a careful verdict.
- Replay as load tests with Locust: smoke, load, stress, spike and soak.
- Test cases for people, Xray and Jira files, JUnit results.
- `cintest init`, `cintest install` and a built-in demo application.
- Messages and reports in English and French.
