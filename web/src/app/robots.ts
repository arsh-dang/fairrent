// SPEC AC-139: a request to crawlers, not a protection. The API refuses strangers by itself.
import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", allow: ["/", "/about"], disallow: ["/api/", "/runs"] } };
}
