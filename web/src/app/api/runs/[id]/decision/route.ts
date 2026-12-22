import { forward } from "@/lib/server/forward";

type Context = { params: Promise<{ id: string }> };

export async function POST(request: Request, { params }: Context): Promise<Response> {
  return forward(request, { id: (await params).id, action: "decision" });
}
