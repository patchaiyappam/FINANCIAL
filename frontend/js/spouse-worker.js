/* Loaded only after the player chooses the local model. Model files are public.
   Only this worker sees the prompt. No inference API or credentials are used. */
let generate;
self.onmessage = async ({data}) => {
    try {
        if (data.type === 'load') {
            const {pipeline, env} = await import('https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1/dist/transformers.min.js');
            env.allowLocalModels = false;
            env.backends.onnx.wasm.numThreads = 1;
            let last = 0;
            generate = await pipeline('text-generation', 'onnx-community/Qwen2.5-0.5B-Instruct', {
                revision: '22942cb7d7ba4cc81bb4673549ca4d4614469b5e',
                dtype: 'q8', device: 'wasm',
                progress_callback(event) {
                    if (event.status !== 'progress' || !event.file.endsWith('.onnx')) return;
                    const size = Math.floor(event.loaded / 1000000);
                    if (size >= last + 5) {
                        last = size;
                        self.postMessage({type:'progress', size});
                    }
                }
            });
            self.postMessage({type:'ready'});
        } else if (data.type === 'reply') {
            // Continue the wife's first-person response instead of asking a small
            // model to identify a speaker or describe the couple in third person.
            const chat = generate.tokenizer.apply_chat_template(data.messages,
                {tokenize:false, add_generation_prompt:true});
            const [result] = await generate(chat + data.opening, {
                max_new_tokens: 32, do_sample: false, repetition_penalty: 1.1,
                return_full_text:false, add_special_tokens:false
            });
            self.postMessage({type:'answer', text:data.opening + result.generated_text});
        }
    } catch {
        self.postMessage({type:'failed'});
    }
};
