# Credits and Licenses

The Aksho Comfy installer scripts in this repository are MIT licensed (see [LICENSE](LICENSE)). The bundle it downloads is composed of third-party projects and models, each under its own license:

| Component | Author / Project | License |
|---|---|---|
| ComfyUI | comfyanonymous / Comfy-Org | GPL-3.0 |
| ComfyUI_IPAdapter_plus | cubiq | GPL-3.0 |
| ComfyUI-Impact-Pack | ltdrdata | GPL-3.0 |
| ComfyUI-Impact-Subpack | ltdrdata | GPL-3.0 |
| RES4LYF | [ClownsharkBatwing](https://github.com/ClownsharkBatwing/RES4LYF) | AGPL-3.0 |
| gligen-xl loader node | Aksho | MIT (this repository) |
| gligen-xl-1024 | [jiuntian](https://huggingface.co/jiuntian/gligen-xl-1024), derived from stabilityai/stable-diffusion-xl-base-1.0; builds on GLIGEN (Li et al., CVPR 2023) and IGLIGEN (Lian et al., 2023) | Apache-2.0 |
| clip_l / clip_g | OpenAI CLIP ViT-L/14 and LAION CLIP ViT-bigG/14 text towers, the same encoders already inside every SDXL checkpoint | MIT (both upstream) |
| qwen_3_06b_base, qwen_3_4b_fp8_mixed, qwen3vl_4b_fp8_scaled | Qwen (Alibaba), repackaged for ComfyUI | Apache-2.0 (upstream) |
| z_image_ae, qwen_image_vae | The Z-Image autoencoder by Tongyi-MAI and the Qwen-Image VAE by Qwen (Alibaba) | Apache-2.0 (upstream) |
| moss_image_sft_bf16, moss_image_sft_int8_convrot | MOSS Image SFT by [OpenMOSS](https://github.com/OpenMOSS/MOSS-Image), repackaged by [Comfy-Org](https://huggingface.co/Comfy-Org/MOSS-Image) | Apache-2.0 |
| qwen3.5_9b_bf16, qwen3.5_9b_w4a8_gptq | Qwen3.5-9B by Qwen (Alibaba), repackaged by [Comfy-Org](https://huggingface.co/Comfy-Org/MOSS-Image) | Apache-2.0 |
| flux2-vae_small | FLUX.2 small decoder by Black Forest Labs, repackaged by [Comfy-Org](https://huggingface.co/Comfy-Org/MOSS-Image) | Apache-2.0 |
| lodestones-8-steps-dmd2-lora | kromoss 8-step DMD2 v2 by tsolful ([Civitai 3006599](https://civitai.com/models/3006599)) | As set by the creator on Civitai: no credit required; selling images, generation services, selling the model and merges allowed |
| PornMaster_Moss_SFT_Turbo_V2_int8_convrot (MOSS Lite v2) | "PornMaster 色情大師 Moss", version SFT_Turbo_V2, by iamddtla ([Civitai model 3008033, version 3474407](https://civitai.com/models/3008033?modelVersionId=3474407), AutoV2 DF43BE6523) | Apache-2.0, as shown on the model page. Credit to the creator, iamddtla |
| mossBaseFingering_v1 | "moss base fingering masturbation", v1, by hamstornado ([Civitai model 3057259, version 3478152](https://civitai.com/models/3057259?modelVersionId=3478152), AutoV2 B97964BE80) | Apache-2.0, as shown on the model page |
| moss_image_sft_pose_control_lora | MOSS Image pose control LoRA by [thedeoxen](https://huggingface.co/thedeoxen/MOSS-Image-pose-controlnet), an adapter on OpenMOSS-Team/MOSS-Image-SFT | Apache-2.0 |
| moss_image_sft_edit_hq_armv5_lora (the MOSS Change edit LoRA) | MOSS-Image-Edit-HQ armV5 by [akhaliq](https://huggingface.co/akhaliq/MOSS-Image-Edit-HQ), a community fine-tune on OpenMOSS-Team/MOSS-Image-SFT (not an OpenMOSS model and not endorsed by OpenMOSS) | Apache-2.0, as declared on the author's model card |
| Dreamhex v5 checkpoint | Vetehine | Redistributed with the author's permission |
| ip_adapter_Noobtest_800000 | [kataragi](https://huggingface.co/kataragi/Noob_ipadapter) | CreativeML OpenRAIL-M (its use-based restrictions carry over to users) |
| CLIP-ViT-H-14-laion2B-s32B-b79K | LAION / OpenCLIP | MIT |
| OpenPose ControlNet (Illustrious) | [windsingai](https://huggingface.co/windsingai/Illustrious-XL-openpose-test) | Apache-2.0 |
| Depth ControlNet | [Eugeoter / noob-sdxl-controlnet-depth](https://huggingface.co/Eugeoter/noob-sdxl-controlnet-depth) (identity confirmed by sha256) | [Fair AI Public License 1.0-SD](https://freedevproject.org/faipl-1.0-sd/) (share-alike; this notice passes the license along) |
| face_yolov9c / hand_yolov9c | [Bingsu/adetailer](https://huggingface.co/Bingsu/adetailer), built on Ultralytics YOLO | Apache-2.0 per the model card; Ultralytics YOLO itself is AGPL-3.0. Not redistributed: the installer downloads both files from the original repository |
| FacesV1 (furry face detector) | "FacesV1" v1.2 by Toad_boi ([Civitai model 207406](https://civitai.com/models/207406)), an Ultralytics YOLOv8 detector | As set by the creator on Civitai: no credit required; derivatives allowed; commercial use for images allowed; selling the model itself is not allowed (the bundle is free). Credit given anyway |
| 4x-AnimeSharp | [Kim2091](https://huggingface.co/Kim2091/AnimeSharp) | CC BY-NC-SA 4.0. Not redistributed: the installer downloads it from the author's repository |
| comfyui-inpaint-nodes | [Acly](https://github.com/Acly/comfyui-inpaint-nodes) | GPL-3.0 |
| big-lama | [Samsung AI / LaMa](https://github.com/advimman/lama), packaged by [Sanster](https://github.com/Sanster/models) | Apache-2.0 |
| Aksho Content Check node | Aksho | MIT (this repository) |
| wd-vit-tagger-v3 | [SmilingWolf](https://huggingface.co/SmilingWolf/wd-vit-tagger-v3), revision 7f6b584d0bd3f55c4531f14ba3d4761b2bccdc0f | Apache-2.0 |
| onnxruntime | Microsoft | MIT |

Every row above marked Apache-2.0 is licensed under the [Apache License, Version 2.0](https://www.apache.org/licenses/LICENSE-2.0).
