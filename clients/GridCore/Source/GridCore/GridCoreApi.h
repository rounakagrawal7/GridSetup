#pragma once

#include "CoreMinimal.h"

struct FGridCoreHealth
{
	bool bOk = false;
	FString Model;
	FString Backend;
	FString Version;
	FString Protocol;
	FString Error;
};

struct FGridCoreApi
{
	static FString NormalizeHost(const FString& InHost);

	static void CheckHealth(
		const FString& Host,
		const FString& Token,
		TFunction<void(const FGridCoreHealth&)> OnDone);

	static void PairWithCode(
		const FString& Host,
		const FString& Code,
		TFunction<void(bool bOk, const FString& Token, const FString& Error)> OnDone);

	static void GetPairCode(
		const FString& Host,
		const FString& Token,
		TFunction<void(const FString& Code)> OnDone);

	static void SendPrompt(
		const FString& Host,
		const FString& Token,
		const FString& ThreadId,
		const FString& RunId,
		const FString& Prompt,
		TFunction<void(bool bOk, const FString& Text, const FString& Error)> OnDone);

	static void RunCommand(
		const FString& Host,
		const FString& Token,
		const FString& Command,
		TFunction<void(bool bOk, const FString& Output, const FString& Error)> OnDone);
};
