# H7000 vendor.img builder

从 `proprietary_vendor_eebbk_H7000` (lineage-20-testing) 的 blobs 组装 vendor 分区镜像。

## 产物

- `vendor-erofs.img` — erofs 格式，匹配新 device tree 的 fstab
- `vendor-ext4.img` — ext4 格式，兼容旧内核

## 流程

1. 克隆 vendor blobs + device tree
2. 解析 `H7000-vendor.mk` 的 PRODUCT_COPY_FILES 映射
3. 解析 `config.fs` 应用属主/权限/capabilities
4. 补挂载点目录、ueventd.rc、build.prop
5. mkfs.erofs / mkfs.ext4

## 注意

这是手工组装，不是完整 ROM 编译。SELinux 标签用 `sepolicy/vendor/file_contexts`
的规则 + 默认 `vendor_file`，不如完整编译精确。
