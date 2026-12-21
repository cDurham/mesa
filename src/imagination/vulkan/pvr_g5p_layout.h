/* SPDX-License-Identifier: MIT */
/*
 * Apple's A9 GPU (G5P): the CPU copies that know the A9's layouts
 * (pvr_arch_g5p_layout.c).
 * reached from the shared files through pvr_g5p_hooks.h.
 */

#ifndef PVR_G5P_LAYOUT_H
#define PVR_G5P_LAYOUT_H

#include <vulkan/vulkan_core.h>

#include "pvr_macros.h"

struct pvr_device;
struct pvr_sub_cmd_transfer;
struct vk_sync;
struct vk_sync_wait;

#ifdef PVR_PER_ARCH

/* The transfer sub-commands of G5P (pvr_arch_queue.c): G9P's CPU copies,
 * unless one of them needs what only this file's copies do (a blit from a
 * block-compressed image, decoded per 4x4 block) */
VkResult PVR_PER_ARCH(g5p_transfer_submit)(struct pvr_device *device, struct pvr_sub_cmd_transfer *sub_cmd,
                                           const struct vk_sync_wait *waits, uint32_t wait_count,
                                           struct vk_sync *signal_sync);
#   define pvr_arch_g5p_transfer_submit PVR_PER_ARCH(g5p_transfer_submit)

struct pvr_g5p_job;
/* After a render's fragments: copy its small-level scratch targets into their levels (pvr_g5p_job.small_fix) */
void PVR_PER_ARCH(g5p_small_level_copy)(struct pvr_device *device, const struct pvr_g5p_job *g);
#   define pvr_arch_g5p_small_level_copy PVR_PER_ARCH(g5p_small_level_copy)

struct pvr_transfer_cmd_surface;
/* VK_EXT_host_image_copy: @extent texels between host memory and @image_surface at @offset, on the calling
 * thread; with @raw_size the surface's first @raw_size bytes as they are laid out */
bool PVR_PER_ARCH(g5p_host_copy)(struct pvr_device *device, const struct pvr_transfer_cmd_surface *image_surface,
                                 bool to_image, void *host, uint32_t row_length, uint32_t rows, size_t raw_size,
                                 const VkOffset3D *offset, const VkExtent3D *extent);
bool PVR_PER_ARCH(g5p_host_copy_images)(struct pvr_device *device, const struct pvr_transfer_cmd_surface *src,
                                        const struct pvr_transfer_cmd_surface *dst, const VkOffset3D *src_offset,
                                        const VkOffset3D *dst_offset, const VkExtent3D *extent);
#   define pvr_arch_g5p_host_copy PVR_PER_ARCH(g5p_host_copy)
#   define pvr_arch_g5p_host_copy_images PVR_PER_ARCH(g5p_host_copy_images)

#endif /* PVR_PER_ARCH */

#endif /* PVR_G5P_LAYOUT_H */
