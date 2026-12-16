import type { ChamaFormState } from "@/lib/chama-types";

/** A server action used with useActionState. */
export type ChamaAction = (prev: ChamaFormState, formData: FormData) => Promise<ChamaFormState>;
