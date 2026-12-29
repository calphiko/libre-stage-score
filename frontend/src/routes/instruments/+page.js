import { redirect } from "@sveltejs/kit";

export function load() {
  redirect(307, "/song-metadata?tab=instruments");
}
