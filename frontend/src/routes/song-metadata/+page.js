import { redirect } from "@sveltejs/kit";

export function load({ url }) {
  if (url.searchParams.get("tab") === "collections") {
    redirect(307, "/songs?tab=collections");
  }
}
