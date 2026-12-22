import { forward } from "@/lib/server/forward";

export function POST(request: Request): Promise<Response> {
  return forward(request, {});
}
