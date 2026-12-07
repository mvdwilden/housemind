// The example of the wall tablet as a web page of its own (E11.56), at docs/try on GitHub Pages.
// Built by tools/build_try.py; texts.json comes from the language files, so the page says what
// the app says. Nothing is loaded from elsewhere and nothing is sent.
import { mount } from "svelte";
import "../app.css";
import Page from "./Page.svelte";

mount(Page, { target: document.getElementById("app")! });
