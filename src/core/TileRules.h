#pragma once

#include <algorithm>

#include "core/Maze.h"

namespace maze {

// 进阶任务 2：高级地块规则
//   - 草地：行走速度降低到原速度的三分之一（单格动画时长变为 3 倍）；
//   - 熔岩：第一次踩到只警告，第二次踩到即判负。
inline constexpr float kGrassSpeedMultiplier = 1.0f / 3.0f;
inline constexpr int kLavaStrikesToFail = 2;

// 当前地块对行走速度的倍率：普通地块 1.0，草地 1/3。
inline float speedMultiplierFor(Tile tile) {
    return (tile == Tile::Grass) ? kGrassSpeedMultiplier : 1.0f;
}

// 踩熔岩计数器：只统计“踩进熔岩”的次数，踩普通地块不会清零。
class LavaTracker {
public:
    void reset() { hits_ = 0; }

    // 进入某个地块后调用；返回本次进入是否达到失败条件。
    bool stepOn(Tile tile) {
        if (tile != Tile::Lava) {
            return false;
        }
        ++hits_;
        return failed();
    }

    int hits() const { return hits_; }
    bool failed() const { return hits_ >= kLavaStrikesToFail; }
    int remaining() const { return std::max(0, kLavaStrikesToFail - hits_); }

private:
    int hits_ = 0;
};

}  // namespace maze
